import calendar
import hashlib
import json
from datetime import date
from decimal import Decimal, ROUND_HALF_UP

from django.core import signing
from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import Q

from folha.models import FolhaPagamento, EventoPagamento, ItemFolha, ResumoFolhaFuncionario
from folha.services import FolhaService
from funcionarios.models import Funcionario
from .models import PlanoRateio, AplicacaoRateio, ParcelaRateio

SALT = 'rateios.previa.v1'


def arredondar_individual(valor):
    return valor.quantize(Decimal('1'), rounding=ROUND_HALF_UP).quantize(Decimal('.01'))


def obter_destino(folha, evento=None):
    if evento is None:
        candidatos = list(folha.eventos.filter(tipo_evento='PF', status='R')[:2])
        if len(candidatos) != 1:
            raise ValidationError('Selecione um evento existente em rascunho para receber os lançamentos.')
        evento = candidatos[0]
    if evento.folha_pagamento_id != folha.pk or evento.status != 'R' or evento.tipo_evento == 'AD':
        raise ValidationError('O destino deve ser um evento em rascunho desta folha, diferente de adiantamento.')
    return evento


def calcular_previa(plano, folha, valor_base, evento=None):
    if not plano.ativo or folha.status != 'R':
        raise ValidationError('Selecione um rateio ativo e uma folha em rascunho.')
    if not plano.provento.ativo or plano.provento.tipo != 'P' or plano.provento.impacto != 'F':
        raise ValidationError('O provento do rateio deve estar ativo e ser do tipo valor fixo.')
    valor_base = Decimal(valor_base)
    if not valor_base.is_finite() or valor_base <= 0 or valor_base > Decimal('99999999.99') or valor_base != valor_base.quantize(Decimal('.01')):
        raise ValidationError('Informe um valor positivo com até duas casas decimais.')
    if AplicacaoRateio.objects.filter(plano=plano, mes=folha.mes, ano=folha.ano).exists():
        raise ValidationError('Este rateio já foi aplicado nesta competência. Consulte o histórico.')
    evento = obter_destino(folha, evento)
    grupos = list(plano.grupos.prefetch_related('funcoes', 'setores'))
    percentual_total = sum((g.percentual for g in grupos), Decimal('0'))
    if not grupos or percentual_total > 100 or any(g.percentual <= 0 for g in grupos):
        raise ValidationError('Cadastre grupos com percentuais positivos, cuja soma não ultrapasse 100%.')
    if not plano.situacoes or not set(plano.situacoes) <= {'A', 'F', 'L'}:
        raise ValidationError('Defina as situações dos funcionários participantes.')

    inicio = date(folha.ano, folha.mes, 1)
    fim = date(folha.ano, folha.mes, calendar.monthrange(folha.ano, folha.mes)[1])
    contratos = folha.contratos_ativos.filter(data_inicio__lte=fim).filter(
        Q(data_fim__isnull=True) | Q(data_fim__gte=inicio))
    base = Funcionario.objects.filter(contratos__in=contratos, participa_folha=True,
                                     status__in=plano.situacoes)
    participantes = set()
    funcoes_usadas = set()
    resultado = []
    total = Decimal('0.00')
    for grupo in grupos:
        funcoes = list(grupo.funcoes.all())
        setores = list(grupo.setores.all())
        ids_funcoes = {f.pk for f in funcoes}
        if not funcoes or funcoes_usadas & ids_funcoes:
            raise ValidationError('Cada grupo deve ter funções, sem repetir a mesma função em outro grupo.')
        funcoes_usadas.update(ids_funcoes)
        funcionarios = base.filter(funcao_id__in=ids_funcoes)
        if setores:
            funcionarios = funcionarios.filter(setor_id__in=[s.pk for s in setores])
        funcionarios = list(funcionarios.select_related('funcao', 'setor').distinct().order_by('nome_completo', 'pk'))
        if not funcionarios:
            raise ValidationError(f'O grupo {grupo.nome} não tem funcionários elegíveis nesta folha. Revise os filtros.')
        if participantes & {f.pk for f in funcionarios}:
            raise ValidationError('Um funcionário não pode receber por mais de um grupo no mesmo rateio.')
        participantes.update(f.pk for f in funcionarios)
        valor_teorico = valor_base * grupo.percentual / 100
        valor_individual = arredondar_individual(valor_teorico / len(funcionarios))
        valor_grupo = valor_individual * len(funcionarios)
        linhas = [{
            'funcionario_id': f.pk, 'nome': f.nome_completo, 'funcao': f.funcao.nome,
            'setor': f.setor.nome, 'situacao': f.status,
            'valor': str(valor_individual),
        } for f in funcionarios]
        resultado.append({
            'nome': grupo.nome, 'percentual': str(grupo.percentual),
            'funcoes': [f.nome for f in funcoes], 'funcao_ids': sorted(ids_funcoes),
            'setores': [s.nome for s in setores], 'setor_ids': [s.pk for s in setores],
            'quantidade': len(funcionarios), 'valor': str(valor_grupo), 'linhas': linhas,
        })
        total += valor_grupo
    if total > valor_base:
        raise ValidationError('O arredondamento ultrapassa o valor total disponível. Revise os percentuais antes de aplicar.')
    return {
        'arredondamento': 'real_inteiro_metade_para_cima',
        'plano_id': plano.pk, 'plano_nome': plano.nome, 'provento_id': plano.provento_id,
        'provento_nome': plano.provento.nome, 'situacoes': plano.situacoes,
        'evento_id': evento.pk, 'evento_descricao': evento.descricao,
        'folha_id': folha.pk, 'mes': folha.mes, 'ano': folha.ano,
        'valor_base': str(valor_base.quantize(Decimal('.01'))),
        'percentual_total': str(percentual_total), 'total_distribuido': str(total),
        'saldo_nao_distribuido': str(valor_base - total), 'grupos': resultado,
    }


def assinatura(previsao):
    return hashlib.sha256(json.dumps(previsao, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def token_previa(previsao):
    return signing.dumps(assinatura(previsao), salt=SALT)


@transaction.atomic
def aplicar_rateio(plano, folha, valor_base, token, usuario, evento=None):
    # Serializa aplicações na mesma folha e alterações de regras deste plano.
    folha = FolhaPagamento.objects.select_for_update().get(pk=folha.pk)
    plano = PlanoRateio.objects.select_for_update().select_related('provento').get(pk=plano.pk)
    evento = obter_destino(folha, evento)
    evento = EventoPagamento.objects.select_for_update().get(pk=evento.pk)
    previsao = calcular_previa(plano, folha, valor_base, evento)
    try:
        confirmada = signing.loads(token, salt=SALT, max_age=1800)
    except signing.BadSignature:
        raise ValidationError('A prévia expirou ou é inválida. Gere uma nova prévia antes de confirmar.')
    if confirmada != assinatura(previsao):
        raise ValidationError('Os dados ou participantes mudaram. Gere uma nova prévia e confira os valores.')

    aplicacao = AplicacaoRateio.objects.create(
        plano=plano, folha=folha, evento=evento, mes=folha.mes, ano=folha.ano,
        valor_base=valor_base, total_distribuido=previsao['total_distribuido'],
        saldo_nao_distribuido=previsao['saldo_nao_distribuido'], snapshot=previsao, usuario=usuario,
    )
    for grupo in previsao['grupos']:
        for linha in grupo['linhas']:
            item = ItemFolha.objects.create(
                folha_pagamento=folha, evento_pagamento=evento, funcionario_id=linha['funcionario_id'],
                provento_desconto=plano.provento, valor_lancado=Decimal(linha['valor']),
                base_calculo=valor_base,
                justificativa=f"{plano.nome} — {grupo['nome']}: {grupo['percentual']}% de R$ {valor_base}, dividido entre {grupo['quantidade']} funcionário(s).",
            )
            ParcelaRateio.objects.create(aplicacao=aplicacao, item=item,
                funcionario_nome=linha['nome'], grupo_nome=grupo['nome'], valor=linha['valor'])
            FolhaService._criar_resumo_funcionario(folha, item.funcionario)
            ResumoFolhaFuncionario.objects.filter(folha_pagamento=folha, funcionario=item.funcionario).update(pago=False, data_pagamento=None)
    evento.calcular_valor_total()
    return aplicacao

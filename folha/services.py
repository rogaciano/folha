"""
Services - Lógica de negócio para geração e manipulação de folhas de pagamento
"""
from decimal import Decimal
from datetime import date, timedelta
from django.db import transaction
from django.core.exceptions import ValidationError

from .models import FolhaPagamento, EventoPagamento, ItemFolha, ResumoFolhaFuncionario
from funcionarios.models import Funcionario, Contrato, LancamentoFixo, Adiantamento
from core.models import ProventoDesconto, LancamentoFixoGeral


class FolhaService:
    """Service para gerenciamento de folhas de pagamento"""
    
    @staticmethod
    def gerar_folha(mes: int, ano: int, criar_evento_padrao: bool = True) -> FolhaPagamento:
        """
        Gera uma nova folha de pagamento para o mês/ano especificado
        
        Args:
            mes: Mês da folha (1-12)
            ano: Ano da folha
            
        Returns:
            FolhaPagamento: Instância da folha criada
        """
        with transaction.atomic():
            # Cria a folha
            folha = FolhaPagamento.objects.create(mes=mes, ano=ano)
            
            # Busca todos os contratos ativos no período
            primeiro_dia = date(ano, mes, 1)
            if mes == 12:
                ultimo_dia = date(ano + 1, 1, 1)
            else:
                ultimo_dia = date(ano, mes + 1, 1)
            
            contratos_ativos = Contrato.objects.filter(
                data_inicio__lt=ultimo_dia,
                funcionario__participa_folha=True  # Apenas funcionários que participam da folha
            ).filter(
                models.Q(data_fim__isnull=True) | models.Q(data_fim__gte=primeiro_dia)
            ).select_related('funcionario', 'tipo_contrato')
            
            # Adiciona contratos ativos à folha
            folha.contratos_ativos.set(contratos_ativos)
            
            # Cria evento padrão se solicitado (para compatibilidade)
            if criar_evento_padrao:
                import calendar
                ultimo_dia_mes = calendar.monthrange(ano, mes)[1]
                data_evento = date(ano, mes, ultimo_dia_mes)
                
                evento = EventoPagamento.objects.create(
                    folha_pagamento=folha,
                    tipo_evento='PF',
                    descricao=f'Pagamento Final {mes:02d}/{ano}',
                    data_evento=data_evento,
                    status='R'
                )
                
                # Processa cada funcionário no evento padrão
                for funcionario in Funcionario.objects.filter(contratos__in=contratos_ativos).distinct():
                    
                    # 1. Lança o salário base
                    FolhaService._lancar_salario_base(folha, evento, funcionario)
                    
                    # 2. Lança os lançamentos fixos gerais
                    FolhaService._lancar_lancamentos_fixos_gerais(folha, evento, funcionario, primeiro_dia, ultimo_dia)
                    
                    # 3. Lança os lançamentos fixos do funcionário
                    FolhaService._lancar_lancamentos_fixos(folha, evento, funcionario, primeiro_dia, ultimo_dia)
                    
                    # 4. Lança adiantamentos pendentes
                    FolhaService._lancar_adiantamentos(folha, evento, funcionario)
                    
                    # 5. Cria o resumo do funcionário
                    FolhaService._criar_resumo_funcionario(folha, funcionario)
                
                # Recalcula o valor total do evento
                evento.calcular_valor_total()
            
            return folha
    
    @staticmethod
    def criar_evento_pagamento(folha: FolhaPagamento, tipo_evento: str, descricao: str,
                               data_evento: date, processar_funcionarios: bool = True) -> EventoPagamento:
        """
        Cria um novo evento de pagamento dentro de uma competência
        
        Args:
            folha: Folha de pagamento (competência)
            tipo_evento: Tipo do evento (AD, PF, 13, FE, RE, OU)
            descricao: Descrição do evento
            data_evento: Data do evento
            processar_funcionarios: Se True, processa todos os funcionários automaticamente
            
        Returns:
            EventoPagamento: Evento criado
        """
        if folha.status != 'R':
            raise ValidationError('Apenas folhas em rascunho podem ter novos eventos')
        
        with transaction.atomic():
            evento = EventoPagamento.objects.create(
                folha_pagamento=folha,
                tipo_evento=tipo_evento,
                descricao=descricao,
                data_evento=data_evento,
                status='R'
            )
            
            if processar_funcionarios:
                # Processa todos os funcionários da folha
                for funcionario in Funcionario.objects.filter(contratos__in=folha.contratos_ativos.all()).distinct():
                    
                    # Lança apenas o salário base (outros lançamentos devem ser manuais)
                    FolhaService._lancar_salario_base(folha, evento, funcionario)
                
                evento.calcular_valor_total()
            
            return evento

    @staticmethod
    def criar_evento_adiantamento_massivo(
        folha: FolhaPagamento,
        descricao: str,
        data_evento: date,
        filtros: dict = None,
        valor: Decimal = None,
        percentual: Decimal = None,
    ) -> EventoPagamento:
        """
        Cria um evento de adiantamento (AD) e lança adiantamentos em massa.

        Args:
            folha: Folha de pagamento (competência)
            descricao: Descrição do evento (ex: Adiantamento Quinzenal 15/MM)
            data_evento: Data do adiantamento
            filtros: Filtros para seleção de funcionários (setor_id, funcao_id, status)
            valor: Valor fixo por funcionário (opcional)
            percentual: Percentual do salário base por funcionário (opcional)

        Returns:
            EventoPagamento: Evento criado com valor_total somado dos adiantamentos
        """
        if folha.status != 'R':
            raise ValidationError('Apenas folhas em rascunho podem ter novos eventos')

        if not valor and not percentual:
            raise ValidationError('Informe um valor fixo ou percentual')

        filtros = filtros or {}

        with transaction.atomic():
            evento = EventoPagamento.objects.create(
                folha_pagamento=folha,
                tipo_evento='AD',
                descricao=descricao,
                data_evento=data_evento,
                status='R',
            )

            # Seleciona funcionários da competência
            funcionarios = list(Funcionario.objects.filter(
                contratos__in=folha.contratos_ativos.all()
            ).distinct())
            if filtros:
                from funcionarios.models import Funcionario as FuncModel
                qs = FuncModel.objects.filter(pk__in=[f.pk for f in funcionarios])
                qs = qs.filter(**filtros)
                funcionarios = list(qs)

            # Busca se já existe um evento de Pagamento Final em rascunho
            evento_pf = folha.eventos.filter(tipo_evento='PF', status='R').first()

            total_evento = Decimal('0')
            for funcionario in funcionarios:
                if valor:
                    valor_adiantamento = valor
                else:
                    valor_adiantamento = (funcionario.salario_na_data(data_evento) * percentual) / Decimal('100')
                
                # Arredondar para 2 casas decimais
                valor_adiantamento = valor_adiantamento.quantize(Decimal('0.01'))

                from funcionarios.models import Adiantamento as AdModel
                adiantamento_obj = AdModel.objects.create(
                    evento_pagamento=evento,
                    funcionario=funcionario,
                    data_adiantamento=data_evento,
                    valor=valor_adiantamento,
                    status='P',
                    observacoes=descricao,
                )

                # Se existe evento PF em rascunho, lança o desconto nele
                if evento_pf:
                    FolhaService._lancar_adiantamentos(folha, evento_pf, funcionario)

                total_evento += valor_adiantamento

            evento.valor_total = total_evento.quantize(Decimal('0.01'))
            evento.save(update_fields=['valor_total'])

            if evento_pf:
                evento_pf.calcular_valor_total()

            # Atualiza os resumos da folha
            for funcionario in funcionarios:
                FolhaService._criar_resumo_funcionario(folha, funcionario)

            return evento

    @staticmethod
    def _salario_base_decimo_terceiro(funcionario: Funcionario, folha: FolhaPagamento, data_evento: date) -> Decimal:
        """Retorna o salário mensal integral vigente para cálculo do 13º salário."""
        import calendar
        dias_mes = calendar.monthrange(folha.ano, folha.mes)[1]
        inicio, fim = date(folha.ano, folha.mes, 1), date(folha.ano, folha.mes, dias_mes)
        contratos = funcionario.contratos_no_periodo(inicio, fim)
        if not contratos:
            raise ValidationError(f'{funcionario.nome_completo}: nenhum contrato vigente em {folha.mes:02d}/{folha.ano}.')
        for contrato in contratos:
            if contrato.data_inicio <= data_evento and (contrato.data_fim is None or contrato.data_fim >= data_evento):
                return contrato.salario_mensal
        return contratos[-1].salario_mensal

    @staticmethod
    def criar_evento_decimo_terceiro(
        folha: FolhaPagamento,
        descricao: str,
        data_evento: date,
        parcela: int = 1,
    ) -> EventoPagamento:
        """
        Cria um evento de 13º salário e lança itens proporcionais à data de admissão por funcionário.

        Regra (projeção anual Jan–Dez, CLT - fração >= 15 dias no mês = 1/12):
        - Valor anual proporcional: salario_mensal * (avos / 12).
        - 1ª parcela: 50% do valor anual proporcional.
        - 2ª parcela: valor anual proporcional menos o que já foi lançado de 13º no ano
          (ou 50% restante caso nenhuma 1ª parcela tenha sido lançada no sistema no ano).
        """
        if folha.status != 'R':
            raise ValidationError('Apenas folhas em rascunho podem ter novos eventos')

        if parcela not in (1, 2):
            raise ValidationError('Parcela deve ser 1 ou 2')

        with transaction.atomic():
            evento = EventoPagamento.objects.create(
                folha_pagamento=folha,
                tipo_evento='13',
                descricao=descricao,
                data_evento=data_evento,
                status='R',
            )

            # Provento específico para 13º
            try:
                provento_13 = ProventoDesconto.objects.get(
                    codigo_referencia='SALARIO_13',
                    tipo='P',
                )
            except ProventoDesconto.DoesNotExist:
                provento_13 = ProventoDesconto.objects.create(
                    nome='13º Salário',
                    codigo_referencia='SALARIO_13',
                    tipo='P',
                    impacto='F',
                )

            # Verifica se já existe algum evento de 13º (não cancelado) no mesmo ano
            existe_13_anterior_no_ano = EventoPagamento.objects.filter(
                folha_pagamento__ano=folha.ano,
                tipo_evento='13',
            ).exclude(status='C').exclude(pk=evento.pk).exists()

            total_evento = Decimal('0')
            for funcionario in Funcionario.objects.filter(contratos__in=folha.contratos_ativos.all()).distinct():
                avos = funcionario.avos_decimo_terceiro(folha.ano)
                if avos <= 0:
                    continue

                salario_base = FolhaService._salario_base_decimo_terceiro(funcionario, folha, data_evento)
                valor_anual = (salario_base * Decimal(avos) / Decimal('12')).quantize(Decimal('0.01'))

                if parcela == 1:
                    valor = (valor_anual * Decimal('0.50')).quantize(Decimal('0.01'))
                    justificativa = (
                        f'13º salário - 1ª parcela ({avos}/12 avos; '
                        f'admissão {funcionario.data_admissao:%d/%m/%Y}; base R$ {salario_base})'
                    )
                else:
                    ja_lancado_13 = ItemFolha.objects.filter(
                        folha_pagamento__ano=folha.ano,
                        evento_pagamento__tipo_evento='13',
                        funcionario=funcionario,
                        provento_desconto=provento_13,
                    ).exclude(
                        evento_pagamento__status='C'
                    ).exclude(
                        evento_pagamento=evento
                    ).aggregate(total=models.Sum('valor_lancado'))['total'] or Decimal('0.00')

                    if ja_lancado_13 > 0:
                        valor = max(Decimal('0.00'), (valor_anual - ja_lancado_13).quantize(Decimal('0.01')))
                        justificativa = (
                            f'13º salário - 2ª parcela ({avos}/12 avos; '
                            f'admissão {funcionario.data_admissao:%d/%m/%Y}; '
                            f'base R$ {salario_base}; descontada 1ª parcela R$ {ja_lancado_13})'
                        )
                    elif existe_13_anterior_no_ano:
                        # Admitido após a 1ª parcela: recebe o proporcional integral na 2ª parcela
                        valor = valor_anual
                        justificativa = (
                            f'13º salário - 2ª parcela integral ({avos}/12 avos; '
                            f'admissão {funcionario.data_admissao:%d/%m/%Y}; base R$ {salario_base})'
                        )
                    else:
                        primeira_estimada = (valor_anual * Decimal('0.50')).quantize(Decimal('0.01'))
                        valor = (valor_anual - primeira_estimada).quantize(Decimal('0.01'))
                        justificativa = (
                            f'13º salário - 2ª parcela ({avos}/12 avos; '
                            f'admissão {funcionario.data_admissao:%d/%m/%Y}; base R$ {salario_base})'
                        )

                if valor <= 0:
                    continue

                ItemFolha.objects.create(
                    folha_pagamento=folha,
                    evento_pagamento=evento,
                    funcionario=funcionario,
                    provento_desconto=provento_13,
                    valor_lancado=valor,
                    base_calculo=salario_base,
                    justificativa=justificativa,
                )
                FolhaService._criar_resumo_funcionario(folha, funcionario)
                total_evento += valor

            evento.valor_total = total_evento.quantize(Decimal('0.01'))
            evento.save(update_fields=['valor_total'])

            return evento
    
    @staticmethod
    def criar_evento_ferias(
        folha: FolhaPagamento,
        funcionario: Funcionario,
        data_evento: date,
        dias_ferias: int = 30,
        descricao: str = None,
    ) -> EventoPagamento:
        """
        Cria um evento de pagamento específico de Férias (FE) para um funcionário.
        Calcula os proventos de férias proporcionais aos dias e o 1/3 Constitucional.
        """
        if folha.status != 'R':
            raise ValidationError('Apenas folhas em rascunho podem receber novos eventos')

        if not descricao:
            descricao = f"Férias {dias_ferias} dias - {funcionario.nome_completo}"

        with transaction.atomic():
            evento = EventoPagamento.objects.create(
                folha_pagamento=folha,
                tipo_evento='FE',
                descricao=descricao,
                data_evento=data_evento,
                status='R',
            )

            provento_ferias, _ = ProventoDesconto.objects.get_or_create(
                codigo_referencia='FERIAS',
                defaults={'nome': 'Férias', 'tipo': 'P', 'impacto': 'F'}
            )
            provento_terco, _ = ProventoDesconto.objects.get_or_create(
                codigo_referencia='TERCO_FERIAS',
                defaults={'nome': '1/3 Constitucional de Férias', 'tipo': 'P', 'impacto': 'F'}
            )

            valor_dia = funcionario.salario_na_data(data_evento) / Decimal('30')
            valor_ferias = (valor_dia * Decimal(str(dias_ferias))).quantize(Decimal('0.01'))
            valor_terco = (valor_ferias / Decimal('3')).quantize(Decimal('0.01'))

            ItemFolha.objects.create(
                folha_pagamento=folha,
                evento_pagamento=evento,
                funcionario=funcionario,
                provento_desconto=provento_ferias,
                valor_lancado=valor_ferias,
                justificativa=f'Férias ({dias_ferias} dias)',
            )

            ItemFolha.objects.create(
                folha_pagamento=folha,
                evento_pagamento=evento,
                funcionario=funcionario,
                provento_desconto=provento_terco,
                valor_lancado=valor_terco,
                justificativa=f'1/3 Constitucional sobre férias ({dias_ferias} dias)',
            )

            evento.calcular_valor_total()
            FolhaService._criar_resumo_funcionario(folha, funcionario)
            return evento

    @staticmethod
    def _lancar_salario_base(folha: FolhaPagamento, evento: EventoPagamento, funcionario: Funcionario):
        """Lança salários por vigência; cada parcela mantém a base do contrato."""
        import calendar
        from funcionarios.models import Ferias

        dias_mes = calendar.monthrange(folha.ano, folha.mes)[1]
        inicio, fim = date(folha.ano, folha.mes, 1), date(folha.ano, folha.mes, dias_mes)
        contratos = funcionario.contratos_no_periodo(inicio, fim)
        if not contratos:
            raise ValidationError(f'{funcionario.nome_completo}: nenhum contrato vigente na competência.')
        dias_ferias = set()
        for ferias in Ferias.objects.filter(
            funcionario=funcionario, data_inicio_gozo__lte=fim,
            data_fim_gozo__gte=inicio,
        ).exclude(status='CA'):
            dia = max(inicio, ferias.data_inicio_gozo)
            while dia <= min(fim, ferias.data_fim_gozo):
                dias_ferias.add(dia)
                dia += timedelta(days=1)

        salario, _ = ProventoDesconto.objects.get_or_create(
            codigo_referencia='SALARIO', defaults={'nome': 'Salário Base', 'tipo': 'P', 'impacto': 'F'},
        )
        for contrato in contratos:
            primeiro = max(inicio, contrato.data_inicio)
            ultimo = min(fim, contrato.data_fim or fim)
            dias = (ultimo - primeiro).days + 1
            ferias_contrato = sum(primeiro <= dia <= ultimo for dia in dias_ferias)
            trabalhados = dias - ferias_contrato
            # Mantém a base de 30 dias usada nas férias; meses sem férias
            # são rateados pelos dias corridos da competência.
            divisor = Decimal('30') if dias_ferias else Decimal(dias_mes)
            if trabalhados and len(dias_ferias) < 30:
                valor = (contrato.salario_mensal * Decimal(trabalhados) / divisor).quantize(Decimal('0.01'))
                ItemFolha.objects.create(
                    folha_pagamento=folha, evento_pagamento=evento, funcionario=funcionario,
                    provento_desconto=salario, valor_lancado=valor, base_calculo=contrato.salario_mensal,
                    justificativa=f'Contrato #{contrato.pk}: {primeiro:%d/%m/%Y} a {ultimo:%d/%m/%Y}; {trabalhados} dias trabalhados; base mensal R$ {contrato.salario_mensal}',
                )
            if ferias_contrato:
                provento_ferias, _ = ProventoDesconto.objects.get_or_create(
                    codigo_referencia='FERIAS', defaults={'nome': 'Férias Gozadas', 'tipo': 'P', 'impacto': 'F'},
                )
                terco, _ = ProventoDesconto.objects.get_or_create(
                    codigo_referencia='TERCO_FERIAS', defaults={'nome': '1/3 Constitucional de Férias', 'tipo': 'P', 'impacto': 'F'},
                )
                divisor_ferias = Decimal(len(dias_ferias)) if len(dias_ferias) >= min(30, dias_mes) else Decimal('30')
                valor = (contrato.salario_mensal * Decimal(ferias_contrato) / divisor_ferias).quantize(Decimal('0.01'))
                for provento, montante in [(provento_ferias, valor), (terco, (valor / Decimal('3')).quantize(Decimal('0.01')))]:
                    ItemFolha.objects.create(
                        folha_pagamento=folha, evento_pagamento=evento, funcionario=funcionario,
                        provento_desconto=provento, valor_lancado=montante, base_calculo=contrato.salario_mensal,
                        justificativa=f'Contrato #{contrato.pk}: férias na competência ({ferias_contrato} dias)',
                    )

    @staticmethod
    def _lancar_lancamentos_fixos_gerais(folha: FolhaPagamento, evento: EventoPagamento,
                                         funcionario: Funcionario, data_inicio: date, data_fim: date):
        """Lança todos os lançamentos fixos gerais ativos para o funcionário"""
        from django.db.models import Q
        
        # Para comparação correta: data_fim é o primeiro dia do mês seguinte,
        # então usamos < ao invés de <= para excluir lançamentos que começam no mês seguinte
        lancamentos_gerais = LancamentoFixoGeral.objects.filter(
            ativo=True,
            data_inicio__lt=data_fim  # Alterado de __lte para __lt
        ).filter(
            Q(data_fim__isnull=True) | Q(data_fim__gte=data_inicio)
        ).select_related('provento_desconto')
        
        for lancamento in lancamentos_gerais:
            # Calcula o valor baseado no tipo de impacto
            if lancamento.provento_desconto.impacto == 'F':
                valor = lancamento.valor or Decimal('0')
                base = None
            else:  # Percentual
                base = funcionario.salario_competencia(folha.mes, folha.ano)
                percentual = lancamento.percentual or Decimal('0')
                valor = (base * percentual) / Decimal('100')
            
            # Ignora lançamentos com valor zero
            if valor <= 0:
                continue
            
            ItemFolha.objects.create(
                folha_pagamento=folha,
                evento_pagamento=evento,
                funcionario=funcionario,
                provento_desconto=lancamento.provento_desconto,
                valor_lancado=valor,
                base_calculo=base,
                justificativa=f'Lançamento fixo geral - {lancamento.observacoes}'
            )
    
    @staticmethod
    def _lancar_lancamentos_fixos(folha: FolhaPagamento, evento: EventoPagamento,
                                   funcionario: Funcionario, data_inicio: date, data_fim: date):
        """Lança todos os lançamentos fixos ativos do funcionário"""
        from django.db.models import Q
        
        # Para comparação correta: data_fim é o primeiro dia do mês seguinte,
        # então usamos < ao invés de <= para excluir lançamentos que começam no mês seguinte
        lancamentos = LancamentoFixo.objects.filter(
            funcionario=funcionario,
            data_inicio__lt=data_fim  # Alterado de __lte para __lt
        ).filter(
            Q(data_fim__isnull=True) | Q(data_fim__gte=data_inicio)
        ).select_related('provento_desconto')
        
        for lancamento in lancamentos:
            # Calcula o valor baseado no tipo de impacto
            if lancamento.provento_desconto.impacto == 'F':
                valor = lancamento.valor or Decimal('0')
                base = None
            else:  # Percentual
                base = funcionario.salario_competencia(folha.mes, folha.ano)
                percentual = lancamento.percentual or Decimal('0')
                valor = (base * percentual) / Decimal('100')
            
            # Ignora lançamentos com valor zero
            if valor <= 0:
                continue
            
            ItemFolha.objects.create(
                folha_pagamento=folha,
                evento_pagamento=evento,
                funcionario=funcionario,
                provento_desconto=lancamento.provento_desconto,
                valor_lancado=valor,
                base_calculo=base,
                justificativa=f'Lançamento fixo - {lancamento.observacoes}'
            )
    
    @staticmethod
    def _lancar_adiantamentos(folha: FolhaPagamento, evento: EventoPagamento, funcionario: Funcionario):
        """Lança adiantamentos pendentes da competência como descontos na folha"""
        adiantamentos_pendentes = Adiantamento.objects.filter(
            funcionario=funcionario,
            data_adiantamento__month=folha.mes,
            data_adiantamento__year=folha.ano,
            status='P'
        )
        
        if not adiantamentos_pendentes.exists():
            return
        
        # Busca ou cria o desconto de adiantamento
        try:
            desconto_adiantamento = ProventoDesconto.objects.get(
                codigo_referencia='ADIANTAMENTO',
                tipo='D'
            )
        except ProventoDesconto.DoesNotExist:
            desconto_adiantamento = ProventoDesconto.objects.create(
                nome='Adiantamento Salarial',
                codigo_referencia='ADIANTAMENTO',
                tipo='D',
                impacto='F'
            )
        
        for adiantamento in adiantamentos_pendentes:
            ItemFolha.objects.create(
                folha_pagamento=folha,
                evento_pagamento=evento,
                funcionario=funcionario,
                provento_desconto=desconto_adiantamento,
                valor_lancado=adiantamento.valor,
                justificativa=f'Adiantamento de {adiantamento.data_adiantamento}',
                adiantamento_origem=adiantamento  # Link direto para rastreabilidade
            )
            
            # Marca o adiantamento como descontado
            adiantamento.status = 'D'
            adiantamento.save()
    
    @staticmethod
    def _criar_resumo_funcionario(folha: FolhaPagamento, funcionario: Funcionario):
        """Cria o resumo da folha para o funcionário"""
        resumo, created = ResumoFolhaFuncionario.objects.get_or_create(
            folha_pagamento=folha,
            funcionario=funcionario
        )
        resumo.calcular_totais()
    
    @staticmethod
    def adicionar_item_manual(evento: EventoPagamento = None, folha: FolhaPagamento = None,
                            funcionario: Funcionario = None, provento_desconto: ProventoDesconto = None,
                            valor: Decimal = None, justificativa: str = '') -> ItemFolha:
        """
        Adiciona um item manual a um evento de pagamento
        
        Args:
            evento: Evento de pagamento (preferencial)
            folha: Folha de pagamento (para compatibilidade - busca/cria evento padrão)
            funcionario: Funcionário
            provento_desconto: Provento ou desconto
            valor: Valor do lançamento
            justificativa: Justificativa do lançamento
            
        Returns:
            ItemFolha: Item criado
            
        Nota:
            Se apenas 'folha' for fornecida, busca ou cria um evento padrão automaticamente.
            Isso mantém compatibilidade com código existente.
        """
        # Compatibilidade: se folha foi passada mas evento não, busca/cria evento padrão
        if folha and not evento:
            # Busca primeiro um evento padrão em rascunho
            evento = folha.eventos.filter(tipo_evento='PF', status='R').first()

            # Se não houver evento PF em rascunho, usa qualquer evento em rascunho
            if not evento:
                evento = folha.eventos.filter(status='R').order_by('data_evento', 'id').first()
            
            # Se não existe, cria um evento padrão
            if not evento:
                evento_pf_existente = folha.eventos.filter(tipo_evento='PF').order_by('data_evento', 'id').first()

                if evento_pf_existente:
                    raise ValidationError(
                        'Já existe um evento de Pagamento Final nesta folha e ele não está em rascunho. Reabra o evento existente para editar.'
                    )

                import calendar
                ultimo_dia = calendar.monthrange(folha.ano, folha.mes)[1]
                data_evento = date(folha.ano, folha.mes, ultimo_dia)
                descricao_evento = f'Pagamento Final {folha.mes:02d}/{folha.ano}'
                
                evento = EventoPagamento.objects.create(
                    folha_pagamento=folha,
                    tipo_evento='PF',
                    descricao=descricao_evento,
                    data_evento=data_evento,
                    status='R'
                )
        
        if not evento:
            raise ValidationError('Evento de pagamento não especificado')
        
        if evento.status != 'R':
            raise ValidationError('Apenas eventos em rascunho podem ser editados')
        
        item = ItemFolha.objects.create(
            folha_pagamento=evento.folha_pagamento,
            evento_pagamento=evento,
            funcionario=funcionario,
            provento_desconto=provento_desconto,
            valor_lancado=valor,
            justificativa=justificativa
        )
        
        # Atualiza o valor total do evento
        evento.calcular_valor_total()
        
        # Atualiza o resumo do funcionário
        FolhaService._criar_resumo_funcionario(evento.folha_pagamento, funcionario)
        
        return item
    
    @staticmethod
    def remover_item(item: ItemFolha):
        """Remove um item de um evento de pagamento"""
        evento = item.evento_pagamento
        folha = item.folha_pagamento
        funcionario = item.funcionario
        adiantamento_origem = item.adiantamento_origem
        
        if evento.status != 'R':
            raise ValidationError('Apenas eventos em rascunho podem ser editados')

        with transaction.atomic():
            item.delete()

            if adiantamento_origem and adiantamento_origem.status == 'D':
                adiantamento_origem.status = 'P'
                adiantamento_origem.save(update_fields=['status'])

            # Atualiza o valor total do evento
            evento.calcular_valor_total()

            # Atualiza o resumo do funcionário
            FolhaService._criar_resumo_funcionario(folha, funcionario)


class AdiantamentoService:
    """Service para gerenciamento de adiantamentos"""
    
    @staticmethod
    def lancar_adiantamento_massivo(filtros: dict, valor: Decimal = None, 
                                    percentual: Decimal = None, 
                                    data_adiantamento: date = None) -> int:
        """
        Lança adiantamentos em massa com base em filtros
        
        Args:
            filtros: Dict com filtros (setor_id, funcao_id, status)
            valor: Valor fixo do adiantamento (se None, usa percentual)
            percentual: Percentual do salário base (se None, usa valor)
            data_adiantamento: Data do adiantamento (default: hoje)
            
        Returns:
            int: Quantidade de adiantamentos criados
        """
        if not valor and not percentual:
            raise ValidationError('Informe um valor fixo ou percentual')
        
        if not data_adiantamento:
            data_adiantamento = date.today()
        
        # Busca funcionários com base nos filtros
        funcionarios = Funcionario.objects.filter(**filtros)
        
        count = 0
        with transaction.atomic():
            for funcionario in funcionarios:
                # Calcula o valor do adiantamento
                if valor:
                    valor_adiantamento = valor
                else:
                    valor_adiantamento = (funcionario.salario_na_data(data_adiantamento) * percentual) / Decimal('100')
                
                Adiantamento.objects.create(
                    funcionario=funcionario,
                    data_adiantamento=data_adiantamento,
                    valor=valor_adiantamento,
                    status='P',
                    observacoes='Adiantamento lançado em massa'
                )
                count += 1
        
        return count


# Import necessário para Q objects
from django.db import models

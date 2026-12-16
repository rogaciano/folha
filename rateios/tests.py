from datetime import date
from decimal import Decimal
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.test import TestCase
from django.urls import reverse
from validate_docbr import CPF

from core.models import Funcao, Setor, TipoContrato, ProventoDesconto
from funcionarios.models import Funcionario, Contrato
from folha.models import FolhaPagamento, ItemFolha, EventoPagamento
from .forms import GruposFormSet
from .models import PlanoRateio, GrupoRateio, AplicacaoRateio
from .services import calcular_previa, aplicar_rateio, token_previa, arredondar_individual


class RateioTest(TestCase):
    def setUp(self):
        self.usuario = get_user_model().objects.create_user(username='rateios')
        self.client.force_login(self.usuario)
        self.folha = FolhaPagamento.objects.create(mes=12, ano=2026)
        self.evento = EventoPagamento.objects.create(folha_pagamento=self.folha, tipo_evento='PF', descricao='Pagamento Final', data_evento=date(2026, 12, 31))
        self.setor = Setor.objects.create(nome='Operação')
        self.tipo = TipoContrato.objects.create(nome='PJ')
        self.senior = Funcao.objects.create(nome='Suporte Sênior')
        self.pleno = Funcao.objects.create(nome='SuportePleno')
        self.gerente = Funcao.objects.create(nome='Gerente')
        self.provento = ProventoDesconto.objects.create(nome='Bônus rateio', codigo_referencia='BON_RATEIO', tipo='P', impacto='F')
        self.plano = PlanoRateio.objects.create(nome='Distribuição mensal', provento=self.provento, situacoes=['A'])
        self.suporte = GrupoRateio.objects.create(plano=self.plano, nome='Suporte', percentual=40)
        self.suporte.funcoes.set([self.senior, self.pleno])
        self.gestao = GrupoRateio.objects.create(plano=self.plano, nome='Gerência', percentual=20)
        self.gestao.funcoes.set([self.gerente])
        self.funcionarios = [self.funcionario('Ana', self.senior), self.funcionario('Bruno', self.pleno),
                             self.funcionario('Carla', self.gerente), self.funcionario('Daniel', self.gerente)]

    def funcionario(self, nome, funcao, **kwargs):
        f = Funcionario.objects.create(nome_completo=nome, cpf=CPF().generate(),
            data_admissao=date(2026, 1, 1), setor=self.setor, funcao=funcao, **kwargs)
        contrato = Contrato.objects.create(funcionario=f, tipo_contrato=self.tipo,
            data_inicio=date(2026, 1, 1), carga_horaria=40, salario_mensal=Decimal('2400'))
        self.folha.contratos_ativos.add(contrato)
        return f

    def previa(self, valor='10000.00', folha=None):
        return calcular_previa(self.plano, folha or self.folha, Decimal(valor))

    def aplicar(self, valor='10000.00', folha=None):
        folha = folha or self.folha
        return aplicar_rateio(self.plano, folha, Decimal(valor), token_previa(self.previa(valor, folha)), self.usuario)

    def test_grupos_saldo_e_gerentes(self):
        p = self.previa()
        self.assertEqual(Decimal(p['total_distribuido']), Decimal('6000'))
        self.assertEqual(Decimal(p['saldo_nao_distribuido']), Decimal('4000'))
        self.assertEqual([Decimal(l['valor']) for l in p['grupos'][0]['linhas']], [Decimal('2000')]*2)
        self.assertEqual([Decimal(l['valor']) for l in p['grupos'][1]['linhas']], [Decimal('1000')]*2)
        self.assertFalse(ItemFolha.objects.exists())

    def test_arredondamento_atualiza_totais_e_saldo(self):
        self.funcionario('Eduardo', self.senior)
        p = self.previa('100.01')
        valores = [Decimal(l['valor']) for l in p['grupos'][0]['linhas']]
        self.assertEqual(valores, [Decimal('13.00')] * 3)
        self.assertEqual(sum(valores), Decimal(p['grupos'][0]['valor']))
        self.assertEqual(Decimal(p['total_distribuido']), Decimal('59.00'))
        self.assertEqual(Decimal(p['saldo_nao_distribuido']), Decimal('41.01'))
        self.assertEqual(Decimal(p['total_distribuido']) + Decimal(p['saldo_nao_distribuido']), Decimal('100.01'))

    def test_filtros_excluem_inativos_fora_da_folha_e_sem_participacao(self):
        self.funcionario('Inativo', self.senior, status='I')
        self.funcionario('Fora da folha', self.senior, participa_folha=False)
        fora = self.funcionario('Sem vínculo', self.senior)
        self.folha.contratos_ativos.remove(fora.contratos.first())
        ferias = self.funcionario('Férias', self.senior, status='F')
        self.assertEqual(self.previa()['grupos'][0]['quantidade'], 2)
        self.plano.situacoes = ['A', 'F']; self.plano.save()
        self.assertEqual(self.previa()['grupos'][0]['quantidade'], 3)
        outro = Setor.objects.create(nome='Outro')
        Funcionario.objects.filter(pk=ferias.pk).update(setor=outro)
        self.suporte.setores.set([self.setor])
        self.assertEqual(self.previa()['grupos'][0]['quantidade'], 2)

    def test_sem_participantes_bloqueia_tudo(self):
        Funcionario.objects.filter(funcao=self.gerente).update(status='I')
        with self.assertRaisesMessage(ValidationError, 'não tem funcionários'):
            self.previa()
        self.assertFalse(AplicacaoRateio.objects.exists())

    def test_aplicacao_atualiza_itens_resumos_e_totais(self):
        a = self.aplicar()
        self.assertEqual(a.parcelas.count(), 4)
        self.assertEqual(self.folha.resumos.count(), 4)
        self.assertEqual(self.folha.total_proventos, Decimal('6000'))
        self.assertEqual(a.evento.valor_total, Decimal('6000'))
        self.assertEqual(a.usuario, self.usuario)

    def test_duplicacao_bloqueada_inclusive_no_banco(self):
        p = self.previa(); token = token_previa(p)
        self.aplicar()
        with self.assertRaisesMessage(ValidationError, 'já foi aplicado'):
            aplicar_rateio(self.plano, self.folha, Decimal('10000'), token, self.usuario)
        with self.assertRaises(IntegrityError), transaction.atomic():
            AplicacaoRateio.objects.create(plano=self.plano, folha=self.folha, mes=12, ano=2026,
                valor_base=1, total_distribuido=1, saldo_nao_distribuido=0, snapshot={})
        self.assertEqual(ItemFolha.objects.count(), 4)

    def test_novo_mes_novo_valor_preserva_historico(self):
        anterior = self.aplicar()
        folha = FolhaPagamento.objects.create(mes=1, ano=2027)
        EventoPagamento.objects.create(folha_pagamento=folha, tipo_evento='PF', descricao='Pagamento Final', data_evento=date(2027, 1, 31))
        folha.contratos_ativos.set(self.folha.contratos_ativos.all())
        novo = self.aplicar('20000', folha)
        self.assertEqual(novo.total_distribuido, '12000.00')
        self.plano.nome = 'Nome alterado'; self.plano.save()
        self.suporte.percentual = 30; self.suporte.save()
        anterior.refresh_from_db()
        self.assertEqual(anterior.snapshot['plano_nome'], 'Distribuição mensal')
        self.assertEqual(Decimal(anterior.snapshot['grupos'][0]['percentual']), 40)
        self.assertEqual(anterior.total_distribuido, Decimal('6000'))

    def test_previa_alterada_ou_adulterada_exige_nova_conferencia(self):
        token = token_previa(self.previa())
        with self.assertRaisesMessage(ValidationError, 'mudaram'):
            aplicar_rateio(self.plano, self.folha, Decimal('9000'), token, self.usuario)
        self.funcionario('Novo participante', self.senior)
        with self.assertRaisesMessage(ValidationError, 'mudaram'):
            aplicar_rateio(self.plano, self.folha, Decimal('10000'), token, self.usuario)
        with self.assertRaisesMessage(ValidationError, 'inválida'):
            aplicar_rateio(self.plano, self.folha, Decimal('10000'), 'falso', self.usuario)
        self.assertFalse(ItemFolha.objects.exists())

    def test_folha_fechada_nao_permite_confirmar(self):
        token = token_previa(self.previa())
        self.folha.fechar_folha()
        with self.assertRaises(ValidationError):
            aplicar_rateio(self.plano, self.folha, Decimal('10000'), token, self.usuario)

    def test_falha_no_lancamento_reverte_aplicacao(self):
        with patch('rateios.services.FolhaService._criar_resumo_funcionario', side_effect=ValidationError('Falha')):
            with self.assertRaises(ValidationError):
                self.aplicar()
        self.assertFalse(AplicacaoRateio.objects.exists())
        self.assertFalse(ItemFolha.objects.exists())
        self.assertEqual(self.folha.eventos.count(), 1)

    def test_soma_maior_100_e_funcoes_repetidas(self):
        self.gestao.percentual = 70; self.gestao.save()
        with self.assertRaisesMessage(ValidationError, '100%'):
            self.previa()
        self.gestao.percentual = 20; self.gestao.save()
        self.gestao.funcoes.add(self.senior)
        with self.assertRaisesMessage(ValidationError, 'mesma função'):
            self.previa()

    def test_historico_preservado_apos_exclusao_de_evento(self):
        aplicacao = self.aplicar()
        aplicacao.evento.delete()
        aplicacao.refresh_from_db()
        self.assertEqual(aplicacao.parcelas.filter(item__isnull=True).count(), 4)
        self.assertEqual(aplicacao.total_distribuido, Decimal('6000'))
        with self.assertRaisesMessage(ValidationError, 'já foi aplicado'):
            self.previa()

    def test_paginas_previa_confirmacao_e_historico(self):
        for url in [reverse('rateios:lista'), reverse('rateios:novo'), reverse('rateios:editar', args=[self.plano.pk])]:
            self.assertEqual(self.client.get(url).status_code, 200)
        url = reverse('rateios:aplicar', args=[self.plano.pk])
        data = {'evento': self.evento.pk, 'valor_base': '10000', 'acao': 'previa'}
        response = self.client.post(url, data)
        self.assertContains(response, '4.000,00')
        self.assertFalse(ItemFolha.objects.exists())
        data.update(acao='confirmar', token=response.context['token'])
        response = self.client.post(url, data)
        aplicacao = AplicacaoRateio.objects.get()
        self.assertRedirects(response, reverse('rateios:historico', args=[aplicacao.pk]))
        self.assertEqual(self.client.post(url, data).status_code, 200)
        self.assertEqual(ItemFolha.objects.count(), 4)

    def test_salvar_regras_e_provento_padrao(self):
        response = self.client.get(reverse('rateios:novo'))
        self.assertEqual(response.context['form']['situacoes'].value(), ['A'])
        data = {
            'nome': 'Outro rateio', 'provento': '', 'situacoes': ['A'], 'ativo': 'on',
            'grupos-TOTAL_FORMS': '2', 'grupos-INITIAL_FORMS': '0',
            'grupos-0-nome': 'Suporte', 'grupos-0-percentual': '40',
            'grupos-0-funcoes': [self.senior.pk, self.pleno.pk],
            'grupos-1-nome': 'Gerência', 'grupos-1-percentual': '20',
            'grupos-1-funcoes': [self.gerente.pk],
        }
        response = self.client.post(reverse('rateios:novo'), data)
        self.assertEqual(response.status_code, 302, response.content[:1000])
        plano = PlanoRateio.objects.get(nome='Outro rateio')
        self.assertEqual(plano.grupos.count(), 2)
        self.assertEqual(plano.provento.codigo_referencia, 'RATEIO_MENSAL')
        data['nome'] = 'Invalido'; data['grupos-1-percentual'] = '90'
        response = self.client.post(reverse('rateios:novo'), data)
        self.assertContains(response, 'não pode ultrapassar 100%')
        self.assertFalse(PlanoRateio.objects.filter(nome='Invalido').exists())

    def test_requer_login(self):
        self.client.logout()
        self.assertEqual(self.client.get(reverse('rateios:lista')).status_code, 302)

    def test_pdf_do_rateio_nao_inclui_outros_valores_da_folha(self):
        from folha.models import EventoPagamento
        from folha.exports import RelatorioPagamentoExporter
        from reportlab.platypus import Paragraph
        outro = EventoPagamento.objects.create(folha_pagamento=self.folha, tipo_evento='OU',
            descricao='Pagamento final', data_evento=date(2026, 12, 31))
        ItemFolha.objects.create(folha_pagamento=self.folha, evento_pagamento=outro,
            funcionario=self.funcionarios[0], provento_desconto=self.provento, valor_lancado=Decimal('9999'))
        aplicacao = self.aplicar()
        exporter = RelatorioPagamentoExporter(self.folha, evento=aplicacao.evento)
        self.assertEqual(sum(r.valor_liquido for r in exporter._resumos_evento()), Decimal('6000'))
        with patch('folha.exports.Paragraph', wraps=Paragraph) as paragraph:
            pdf = exporter.export_pdf()
        self.assertTrue(pdf.getvalue().startswith(b'%PDF'))
        textos = ' '.join(str(c.args[0]) for c in paragraph.call_args_list)
        self.assertIn('6,000.00', textos)
        self.assertNotIn('15,999.00', textos)


    def test_arredondamento_exemplos_e_limite_meio_real(self):
        for entrada, esperado in [('191.15', '191.00'), ('477.85', '478.00'),
                                  ('191.49', '191.00'), ('191.50', '192.00'),
                                  ('192.50', '193.00'), ('191.4999', '191.00')]:
            with self.subTest(entrada=entrada):
                self.assertEqual(arredondar_individual(Decimal(entrada)), Decimal(esperado))

    def test_aplica_valores_inteiros_e_preserva_snapshot_antigo(self):
        aplicacao = self.aplicar('2389.25')
        self.assertEqual(list(aplicacao.parcelas.values_list('valor', flat=True)),
                         [Decimal('478'), Decimal('478'), Decimal('239'), Decimal('239')])
        self.assertEqual(aplicacao.evento.valor_total, Decimal('1434'))
        aplicacao.refresh_from_db()
        self.assertEqual(aplicacao.saldo_nao_distribuido, Decimal('955.25'))
        self.assertEqual(aplicacao.snapshot['arredondamento'], 'real_inteiro_metade_para_cima')
        antigo = aplicacao.snapshot.copy()
        antigo.pop('arredondamento')
        antigo['grupos'][0]['linhas'][0]['valor'] = '477.85'
        aplicacao.snapshot = antigo
        aplicacao.save()
        response = self.client.get(reverse('rateios:historico', args=[aplicacao.pk]))
        self.assertContains(response, '477,85')
        self.assertNotContains(response, 'Cada valor individual é arredondado')

    def test_arredondamento_nao_ultrapassa_orcamento(self):
        self.suporte.percentual = 100
        self.suporte.save()
        self.gestao.delete()
        with self.assertRaisesMessage(ValidationError, 'ultrapassa'):
            self.previa('3.00')


    def test_rateio_soma_no_pagamento_final_sem_criar_evento(self):
        original = ItemFolha.objects.create(folha_pagamento=self.folha, evento_pagamento=self.evento,
            funcionario=self.funcionarios[0], provento_desconto=self.provento, valor_lancado=Decimal('2400'))
        aplicacao = self.aplicar()
        self.assertEqual(aplicacao.evento_id, self.evento.pk)
        self.assertEqual(self.folha.eventos.count(), 1)
        self.evento.refresh_from_db()
        original.refresh_from_db()
        self.assertEqual(original.valor_lancado, Decimal('2400'))
        self.assertEqual(self.evento.valor_total, Decimal('8400'))
        self.assertEqual(self.folha.resumos.get(funcionario=self.funcionarios[0]).total_proventos, Decimal('4400'))

    def test_dois_planos_podem_usar_mesmo_destino(self):
        primeiro = self.aplicar()
        segundo = PlanoRateio.objects.create(nome='Outro plano', provento=self.provento, situacoes=['A'])
        grupo = GrupoRateio.objects.create(plano=segundo, nome='Gerência', percentual=20)
        grupo.funcoes.set([self.gerente])
        previa = calcular_previa(segundo, self.folha, Decimal('10000'), self.evento)
        aplicacao = aplicar_rateio(segundo, self.folha, Decimal('10000'), token_previa(previa), self.usuario, evento=self.evento)
        self.assertEqual(primeiro.evento_id, aplicacao.evento_id)
        self.evento.refresh_from_db()
        self.assertEqual(self.evento.valor_total, Decimal('8000'))
        self.assertEqual(self.folha.eventos.count(), 1)

    def test_destino_invalido_e_troca_apos_previa(self):
        from .forms import AplicarForm
        outro = EventoPagamento.objects.create(folha_pagamento=self.folha, tipo_evento='OU',
            descricao='Outro destino', data_evento=date(2026, 12, 31))
        token = token_previa(self.previa())
        with self.assertRaisesMessage(ValidationError, 'mudaram'):
            aplicar_rateio(self.plano, self.folha, Decimal('10000'), token, self.usuario, evento=outro)
        outro.tipo_evento='AD'; outro.save()
        with self.assertRaises(ValidationError):
            calcular_previa(self.plano, self.folha, Decimal('10000'), outro)
        self.assertNotIn(outro, AplicarForm().fields['evento'].queryset)
        self.evento.status='F'; self.evento.save()
        with self.assertRaises(ValidationError):
            aplicar_rateio(self.plano, self.folha, Decimal('10000'), token, self.usuario, evento=self.evento)
        self.assertFalse(AplicacaoRateio.objects.exists())

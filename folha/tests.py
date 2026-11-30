"""
Testes para o app Folha de Pagamento
"""
from django.test import TestCase
from django.core.exceptions import ValidationError
from datetime import date
from decimal import Decimal
from validate_docbr import CPF

from core.models import Setor, Funcao, TipoContrato, ProventoDesconto
from funcionarios.models import Funcionario, Contrato, LancamentoFixo, Adiantamento, Ferias
from folha.models import FolhaPagamento, ItemFolha, ResumoFolhaFuncionario
from folha.services import FolhaService, AdiantamentoService


class FolhaPagamentoModelTest(TestCase):
    """Testes para o modelo FolhaPagamento"""

    def test_folha_creation(self):
        """Testa criação de folha"""
        folha = FolhaPagamento.objects.create(
            mes=1,
            ano=2024
        )
        self.assertEqual(folha.mes, 1)
        self.assertEqual(folha.ano, 2024)
        self.assertEqual(folha.status, 'R')

    def test_folha_periodo_referencia(self):
        """Testa formatação do período de referência"""
        folha = FolhaPagamento.objects.create(mes=3, ano=2024)
        self.assertEqual(folha.periodo_referencia, '03/2024')

    def test_folha_mes_invalido(self):
        """Testa validação de mês inválido"""
        folha = FolhaPagamento(mes=13, ano=2024)
        with self.assertRaises(ValidationError):
            folha.save()

    def test_folha_duplicada(self):
        """Testa que não pode haver folhas duplicadas para o mesmo período"""
        FolhaPagamento.objects.create(mes=1, ano=2024)
        folha_duplicada = FolhaPagamento(mes=1, ano=2024)
        with self.assertRaises(ValidationError):
            folha_duplicada.save()

    def test_fechar_folha(self):
        """Testa fechamento de folha"""
        folha = FolhaPagamento.objects.create(mes=1, ano=2024)
        folha.fechar_folha()
        self.assertEqual(folha.status, 'F')
        self.assertIsNotNone(folha.data_fechamento)

    def test_reabrir_folha(self):
        """Testa reabertura de folha"""
        folha = FolhaPagamento.objects.create(mes=1, ano=2024)
        folha.fechar_folha()
        folha.reabrir_folha()
        self.assertEqual(folha.status, 'R')
        self.assertIsNone(folha.data_fechamento)


class FolhaServiceTest(TestCase):
    """Testes para o FolhaService"""

    def setUp(self):
        self.cpf_generator = CPF()
        # Cria dados básicos
        self.setor = Setor.objects.create(nome='TI')
        self.funcao = Funcao.objects.create(nome='Desenvolvedor')
        self.tipo_contrato = TipoContrato.objects.create(nome='CLT')
        
        self.funcionario = Funcionario.objects.create(
            nome_completo='João Silva',
            cpf=self.cpf_generator.generate(),
            data_admissao=date(2023, 1, 1),
            funcao=self.funcao,
            setor=self.setor,
            salario_base=getattr(self, 'salario_teste', Decimal('6000.00'))
        )
        
        self.contrato = Contrato.objects.create(
            funcionario=self.funcionario,
            tipo_contrato=self.tipo_contrato,
            salario_mensal=getattr(self, 'salario_teste', Decimal('6000.00')),
            data_inicio=date(2023, 1, 1),
            carga_horaria=40
        )
        
        # Cria provento de salário
        ProventoDesconto.objects.create(
            nome='Salário Base',
            codigo_referencia='SALARIO',
            tipo='P',
            impacto='F'
        )

    def test_gerar_folha(self):
        """Testa geração de folha de pagamento"""
        folha = FolhaService.gerar_folha(mes=1, ano=2024)
        
        self.assertIsNotNone(folha)
        self.assertEqual(folha.mes, 1)
        self.assertEqual(folha.ano, 2024)
        
        # Verifica se o salário foi lançado
        itens = ItemFolha.objects.filter(folha_pagamento=folha)
        self.assertTrue(itens.exists())
        
        # Verifica se o contrato está vinculado
        self.assertIn(self.contrato, folha.contratos_ativos.all())

    def test_gerar_folha_com_lancamento_fixo(self):
        """Testa geração de folha com lançamento fixo"""
        # Cria um provento
        provento = ProventoDesconto.objects.create(
            nome='Vale Transporte',
            codigo_referencia='VT',
            tipo='P',
            impacto='F'
        )
        
        # Cria lançamento fixo
        LancamentoFixo.objects.create(
            funcionario=self.funcionario,
            provento_desconto=provento,
            valor=Decimal('200.00'),
            data_inicio=date(2023, 1, 1)
        )
        
        folha = FolhaService.gerar_folha(mes=1, ano=2024)
        
        # Verifica se o lançamento fixo foi incluído
        itens_vt = ItemFolha.objects.filter(
            folha_pagamento=folha,
            provento_desconto=provento
        )
        self.assertTrue(itens_vt.exists())
        self.assertEqual(itens_vt.first().valor_lancado, Decimal('200.00'))

    def test_gerar_folha_com_adiantamento(self):
        """Testa geração de folha com adiantamento pendente"""
        # Cria adiantamento no mês da competência
        adiantamento = Adiantamento.objects.create(
            funcionario=self.funcionario,
            data_adiantamento=date(2024, 1, 15),
            valor=Decimal('1000.00'),
            status='P'
        )
        
        folha = FolhaService.gerar_folha(mes=1, ano=2024)
        
        # Verifica se o adiantamento foi descontado
        adiantamento.refresh_from_db()
        self.assertEqual(adiantamento.status, 'D')

    def test_gerar_folha_com_ferias(self):
        """Testa cálculo proporcional de férias e saldo de salário na folha"""
        # Funcionário tem férias de 10 dias em Janeiro (10 a 19/01/2024)
        Ferias.objects.create(
            funcionario=self.funcionario,
            periodo_aquisitivo_inicio=date(2023, 1, 1),
            periodo_aquisitivo_fim=date(2023, 12, 31),
            data_inicio_gozo=date(2024, 1, 10),
            data_fim_gozo=date(2024, 1, 19),
            status='EG'
        )
        folha = FolhaService.gerar_folha(mes=1, ano=2024)
        
        # Salário 6000 / 30 = 200/dia
        # 21 dias trabalhados (31 - 10) = 4200.00
        # 10 dias férias = 2000.00
        # 1/3 de férias = 666.67
        item_salario = ItemFolha.objects.get(
            folha_pagamento=folha,
            provento_desconto__codigo_referencia='SALARIO'
        )
        self.assertEqual(item_salario.valor_lancado, Decimal('4200.00'))

        item_ferias = ItemFolha.objects.get(
            folha_pagamento=folha,
            provento_desconto__codigo_referencia='FERIAS'
        )
        self.assertEqual(item_ferias.valor_lancado, Decimal('2000.00'))

        item_terco = ItemFolha.objects.get(
            folha_pagamento=folha,
            provento_desconto__codigo_referencia='TERCO_FERIAS'
        )
        self.assertEqual(item_terco.valor_lancado, Decimal('666.67'))

    def test_adicionar_item_manual(self):
        """Testa adição de item manual à folha"""
        folha = FolhaPagamento.objects.create(mes=1, ano=2024)
        
        provento = ProventoDesconto.objects.create(
            nome='Hora Extra',
            codigo_referencia='HE',
            tipo='P',
            impacto='F'
        )
        
        item = FolhaService.adicionar_item_manual(
            folha=folha,
            funcionario=self.funcionario,
            provento_desconto=provento,
            valor=Decimal('500.00'),
            justificativa='Horas extras do mês'
        )
        
        self.assertIsNotNone(item)
        self.assertEqual(item.valor_lancado, Decimal('500.00'))


class AdiantamentoServiceTest(TestCase):
    """Testes para o AdiantamentoService"""

    def setUp(self):
        self.cpf_generator = CPF()
        setor = Setor.objects.create(nome='TI')
        funcao = Funcao.objects.create(nome='Desenvolvedor')
        
        self.funcionario1 = Funcionario.objects.create(
            nome_completo='João Silva',
            cpf=self.cpf_generator.generate(),
            data_admissao=date(2023, 1, 1),
            funcao=funcao,
            setor=setor,
            salario_base=Decimal('5000.00')
        )
        
        self.funcionario2 = Funcionario.objects.create(
            nome_completo='Maria Santos',
            cpf=self.cpf_generator.generate(),
            data_admissao=date(2023, 1, 1),
            funcao=funcao,
            setor=setor,
            salario_base=Decimal('4000.00')
        )

        tipo = TipoContrato.objects.create(nome='CLT')
        for funcionario in (self.funcionario1, self.funcionario2):
            Contrato.objects.create(
                funcionario=funcionario, tipo_contrato=tipo, data_inicio=date(2023, 1, 1),
                carga_horaria=40, salario_mensal=funcionario.salario_base,
            )

    def test_adiantamento_massivo_valor_fixo(self):
        """Testa lançamento de adiantamento massivo com valor fixo"""
        count = AdiantamentoService.lancar_adiantamento_massivo(
            filtros={'status': 'A'},
            valor=Decimal('1000.00'),
            data_adiantamento=date.today()
        )
        
        self.assertEqual(count, 2)
        
        adiantamentos = Adiantamento.objects.filter(status='P')
        self.assertEqual(adiantamentos.count(), 2)

    def test_adiantamento_massivo_percentual(self):
        """Testa lançamento de adiantamento massivo com percentual"""
        count = AdiantamentoService.lancar_adiantamento_massivo(
            filtros={'status': 'A'},
            percentual=Decimal('20.00'),
            data_adiantamento=date.today()
        )
        
        self.assertEqual(count, 2)
        
        # Verifica valores calculados
        adiantamento1 = Adiantamento.objects.get(funcionario=self.funcionario1)
        self.assertEqual(adiantamento1.valor, Decimal('1000.00'))  # 20% de 5000
        
        adiantamento2 = Adiantamento.objects.get(funcionario=self.funcionario2)
        self.assertEqual(adiantamento2.valor, Decimal('800.00'))  # 20% de 4000



class RelatorioAdiantamentoTest(TestCase):
    salario_teste = Decimal('2400.00')
    setUp = FolhaServiceTest.setUp

    def preparar(self):
        from django.contrib.auth import get_user_model
        self.client.force_login(get_user_model().objects.create_user(username='relatorio'))
        self.funcionario.salario_base = Decimal('2400.00')
        self.funcionario.save()
        self.antigo = Adiantamento.objects.create(
            funcionario=self.funcionario, data_adiantamento=date(2026, 9, 15),
            valor=Decimal('1100.00'), status='D', observacoes='Adiantamento Quinzenal 15/09',
        )
        self.folha = FolhaService.gerar_folha(9, 2026)
        self.evento = FolhaService.criar_evento_adiantamento_massivo(
            self.folha, 'Adiantamento Quinzenal 15/09', date(2026, 9, 15), percentual=Decimal('50'),
        )
        self.ad = self.evento.adiantamentos.get()

    def test_relatorio_exclui_orfaos_e_outros_eventos(self):
        from django.urls import reverse
        self.preparar()
        outro = FolhaService.criar_evento_adiantamento_massivo(
            self.folha, 'Outro adiantamento', date(2026, 9, 15), valor=Decimal('100'),
        )
        resposta = self.client.get(reverse('folha:detail', args=[self.folha.pk]), {'evento': self.evento.pk})
        self.assertEqual(resposta.status_code, 200)
        linhas = resposta.context['resumo_evento_list']
        self.assertEqual(len(linhas), 1)
        self.assertEqual(linhas[0]['valor_liquido'], Decimal('1200.00'))
        self.assertEqual(outro.get_resumos_adiantamento()[0].valor, Decimal('100.00'))
        self.assertNotContains(resposta, 'Detalhamento Completo')

    def test_consolidado_e_total_ao_fechar(self):
        self.preparar()
        resumo = self.folha.resumos.get()
        self.assertEqual(resumo.total_proventos, Decimal('2400.00'))
        self.assertEqual(resumo.total_descontos, Decimal('1200.00'))
        self.assertEqual(resumo.valor_liquido, Decimal('1200.00'))
        self.evento.fechar_evento()
        self.assertEqual(self.evento.valor_total, Decimal('1200.00'))

    def test_pagamento_so_altera_registros_do_evento(self):
        from django.urls import reverse
        self.preparar()
        outro = Adiantamento.objects.create(
            funcionario=self.funcionario, data_adiantamento=date(2026, 9, 15),
            valor=Decimal('90'), status='P',
        )
        url = reverse('folha:evento_funcionario_toggle_pago', args=[self.evento.pk, self.funcionario.pk])
        self.assertEqual(self.client.post(url).status_code, 302)
        self.ad.refresh_from_db(); self.antigo.refresh_from_db(); outro.refresh_from_db(); self.evento.refresh_from_db()
        self.assertTrue(self.ad.pago)
        self.assertFalse(self.antigo.pago)
        self.assertFalse(outro.pago)
        self.assertEqual(self.evento.status, 'P')
        self.assertFalse(self.folha.resumos.get().pago)
        self.client.post(url)
        self.ad.refresh_from_db(); self.evento.refresh_from_db()
        self.assertFalse(self.ad.pago)
        self.assertEqual(self.evento.status, 'F')

    def test_migracao_recupera_apenas_vinculo_comprovado(self):
        from importlib import import_module
        from django.apps import apps
        from django.db import connection
        from types import SimpleNamespace
        self.preparar()
        self.ad.evento_pagamento = None
        self.ad.save()
        migracao = import_module('funcionarios.migrations.0007_adiantamento_evento_pagamento')
        migracao.vincular_adiantamentos(apps, SimpleNamespace(connection=connection))
        self.ad.refresh_from_db(); self.antigo.refresh_from_db()
        self.assertEqual(self.ad.evento_pagamento_id, self.evento.pk)
        self.assertIsNone(self.antigo.evento_pagamento_id)

    def test_pdf_e_recibo_usam_apenas_evento(self):
        from folha.exports import RelatorioPagamentoExporter, HoleriteExporter
        from reportlab.platypus import Paragraph
        from unittest.mock import patch
        self.preparar()
        with patch('folha.exports.Paragraph', wraps=Paragraph) as paragraph:
            pdf = RelatorioPagamentoExporter(self.folha, self.evento).export_pdf()
        textos = ' '.join(str(call.args[0]) for call in paragraph.call_args_list)
        self.assertIn('1,200.00', textos)
        self.assertNotIn('1,100.00', textos)
        self.assertTrue(pdf.getvalue().startswith(b'%PDF'))
        recibo = HoleriteExporter(self.folha, self.funcionario, self.evento)
        self.assertEqual(sum(i.valor_lancado for i in recibo.itens), Decimal('1200.00'))
        self.assertTrue(recibo.export_pdf().getvalue().startswith(b'%PDF'))

    def test_agrupa_funcionario_e_exclui_cancelados(self):
        self.preparar()
        Adiantamento.objects.create(
            evento_pagamento=self.evento, funcionario=self.funcionario,
            data_adiantamento=date(2026, 9, 15), valor=Decimal('50'), status='P',
        )
        Adiantamento.objects.create(
            evento_pagamento=self.evento, funcionario=self.funcionario,
            data_adiantamento=date(2026, 9, 15), valor=Decimal('90'), status='C',
        )
        linhas = self.evento.get_resumos_adiantamento()
        self.assertEqual(len(linhas), 1)
        self.assertEqual(linhas[0].valor, Decimal('1250.00'))


class SalarioPorContratoTest(TestCase):
    setUp = FolhaServiceTest.setUp

    def trocar_contrato(self, inicio=date(2024, 9, 16), salario=Decimal('9000.00')):
        from datetime import timedelta
        self.contrato.data_fim = inicio - timedelta(days=1)
        self.contrato.save()
        return Contrato.objects.create(
            funcionario=self.funcionario, tipo_contrato=self.tipo_contrato,
            data_inicio=inicio, carga_horaria=40, salario_mensal=salario,
        )

    def test_rateio_setembro_e_lancamentos_sem_duplicacao(self):
        self.trocar_contrato()
        bonus = ProventoDesconto.objects.create(nome='Bonus', codigo_referencia='BON', tipo='P', impacto='P')
        LancamentoFixo.objects.create(funcionario=self.funcionario, provento_desconto=bonus,
                                      percentual=Decimal('10'), data_inicio=date(2023, 1, 1))
        folha = FolhaService.gerar_folha(9, 2024)
        salarios = folha.itens.filter(provento_desconto__codigo_referencia='SALARIO').order_by('pk')
        self.assertEqual(list(salarios.values_list('valor_lancado', flat=True)), [Decimal('3000'), Decimal('4500')])
        self.assertEqual(list(salarios.values_list('base_calculo', flat=True)), [Decimal('6000'), Decimal('9000')])
        self.assertEqual(folha.itens.get(provento_desconto=bonus).valor_lancado, Decimal('750'))
        self.assertEqual(folha.resumos.count(), 1)
        self.assertEqual(folha.total_proventos, Decimal('8250'))

    def test_competencias_passadas_e_futuras(self):
        self.trocar_contrato(date(2024, 10, 1))
        setembro = FolhaService.gerar_folha(9, 2024)
        outubro = FolhaService.gerar_folha(10, 2024)
        self.assertEqual(setembro.total_proventos, Decimal('6000'))
        self.assertEqual(setembro.contratos_ativos.count(), 1)
        self.assertEqual(outubro.total_proventos, Decimal('9000'))
        self.assertEqual(outubro.contratos_ativos.count(), 1)

    def test_adiantamento_usa_salario_na_data_do_evento(self):
        self.trocar_contrato()
        folha = FolhaService.gerar_folha(9, 2024)
        primeiro = FolhaService.criar_evento_adiantamento_massivo(
            folha, 'Antes do reajuste', date(2024, 9, 10), percentual=Decimal('50'))
        segundo = FolhaService.criar_evento_adiantamento_massivo(
            folha, 'Depois do reajuste', date(2024, 9, 20), percentual=Decimal('50'))
        self.assertEqual(primeiro.valor_total, Decimal('3000'))
        self.assertEqual(segundo.valor_total, Decimal('4500'))

    def test_mes_de_31_dias_tem_base_consistente_com_itens(self):
        self.trocar_contrato(date(2024, 7, 16), Decimal('8500'))
        folha = FolhaService.gerar_folha(7, 2024)
        self.assertEqual(folha.total_proventos, self.funcionario.salario_competencia(7, 2024))
        self.assertEqual(folha.total_proventos, Decimal('7290.33'))

    def test_fevereiro_bissexto_paga_salario_integral(self):
        folha = FolhaService.gerar_folha(2, 2024)
        self.assertEqual(folha.total_proventos, Decimal('6000'))

    def test_reajuste_nao_altera_folha_gerada(self):
        folha = FolhaService.gerar_folha(9, 2024)
        itens = list(folha.itens.values('pk', 'valor_lancado', 'base_calculo'))
        self.trocar_contrato()
        self.assertEqual(list(folha.itens.values('pk', 'valor_lancado', 'base_calculo')), itens)
        self.assertEqual(folha.resumos.get().valor_liquido, Decimal('6000'))


class ConsultaAdiantamentosFuncionarioTest(TestCase):
    setUp = FolhaServiceTest.setUp
    preparar = RelatorioAdiantamentoTest.preparar
    salario_teste = Decimal('2400.00')

    def test_aba_funcionario_separa_fantasmas(self):
        from django.urls import reverse
        self.preparar()
        duplicado = Adiantamento.objects.create(
            funcionario=self.funcionario, data_adiantamento=date(2026, 9, 15),
            valor=Decimal('1200'), status='D',
        )
        resposta = self.client.get(reverse('funcionarios:detail', args=[self.funcionario.pk]))
        self.assertEqual([ad.pk for ad in resposta.context['adiantamentos']], [self.ad.pk])
        self.assertEqual(resposta.context['adiantamentos_sem_vinculo'], 2)
        self.assertNotContains(resposta, '1.100,00')
        self.assertContains(resposta, 'Consultar registros sem vínculo')
        self.assertTrue(Adiantamento.objects.filter(pk=duplicado.pk).exists())
        self.assertTrue(Adiantamento.objects.filter(pk=self.antigo.pk, status='D').exists())

    def test_lista_geral_e_consulta_dos_antigos(self):
        from django.urls import reverse
        self.preparar()
        url = reverse('funcionarios:adiantamento_list')
        resposta = self.client.get(url, {'mes': '9', 'ano': '2026', 'status': 'D'})
        self.assertEqual([ad.pk for ad in resposta.context['adiantamentos']], [self.ad.pk])
        resposta = self.client.get(url, {'registros': 'sem_vinculo', 'funcionario': self.funcionario.pk, 'mes': '9', 'ano': '2026'})
        self.assertEqual([ad.pk for ad in resposta.context['adiantamentos']], [self.antigo.pk])
        self.assertContains(resposta, 'Sem vínculo')
        self.assertContains(resposta, '1.100,00')

    def test_preserva_manuais_pendentes_e_descontos_vinculados(self):
        self.preparar()
        manual = Adiantamento.objects.create(funcionario=self.funcionario,
            data_adiantamento=date(2026, 8, 15), valor=Decimal('700'), status='P')
        cancelado = Adiantamento.objects.create(funcionario=self.funcionario,
            data_adiantamento=date(2026, 8, 15), valor=Decimal('500'), status='C')
        # Desconto válido anterior à vinculação direta ao evento.
        self.ad.evento_pagamento = None
        self.ad.save()
        ids = set(Adiantamento.objects.para_exibicao().values_list('pk', flat=True))
        self.assertEqual(ids, {manual.pk, cancelado.pk, self.ad.pk})

    def test_evento_sem_desconto_ainda_e_valido(self):
        self.preparar()
        ItemFolha.objects.filter(adiantamento_origem=self.ad).delete()
        self.assertTrue(Adiantamento.objects.para_exibicao().filter(pk=self.ad.pk).exists())

    def test_fantasmas_nao_ocupam_limite_de_dez_registros(self):
        from django.urls import reverse
        self.preparar()
        for _ in range(12):
            Adiantamento.objects.create(funcionario=self.funcionario,
                data_adiantamento=date(2026, 10, 15), valor=Decimal('100'), status='D')
        resposta = self.client.get(reverse('funcionarios:detail', args=[self.funcionario.pk]))
        self.assertEqual([ad.pk for ad in resposta.context['adiantamentos']], [self.ad.pk])


class DecimoTerceiroProporcionalTest(TestCase):
    """Testes para o cálculo proporcional do 13º salário pela data de admissão"""

    def setUp(self):
        self.cpf_generator = CPF()
        self.setor = Setor.objects.create(nome='TI')
        self.funcao = Funcao.objects.create(nome='Desenvolvedor')
        self.tipo_contrato = TipoContrato.objects.create(nome='CLT')
        ProventoDesconto.objects.create(
            nome='Salário Base',
            codigo_referencia='SALARIO',
            tipo='P',
            impacto='F',
        )

    def _criar_funcionario(self, nome, data_admissao, salario):
        func = Funcionario.objects.create(
            nome_completo=nome,
            cpf=self.cpf_generator.generate(),
            data_admissao=data_admissao,
            funcao=self.funcao,
            setor=self.setor,
            salario_base=salario,
        )
        Contrato.objects.create(
            funcionario=func,
            tipo_contrato=self.tipo_contrato,
            data_inicio=data_admissao,
            carga_horaria=40,
            salario_mensal=salario,
        )
        return func

    def test_avos_decimo_terceiro_regras_clt(self):
        """Valida contagem de avos pela regra de >= 15 dias trabalhados no mês"""
        casos = [
            (date(2025, 12, 20), 2026, 12),  # Ano anterior -> integral
            (date(2026, 1, 17), 2026, 12),   # Jan (31 dias): 31-17+1 = 15 dias -> conta Jan
            (date(2026, 1, 18), 2026, 11),   # Jan (31 dias): 31-18+1 = 14 dias -> não conta Jan
            (date(2026, 2, 14), 2026, 11),   # Fev não bissexto (28 dias): 15 dias -> conta Fev
            (date(2026, 2, 15), 2026, 10),   # Fev não bissexto (28 dias): 14 dias -> não conta Fev
            (date(2024, 2, 15), 2024, 11),   # Fev bissexto (29 dias): 15 dias -> conta Fev
            (date(2026, 8, 1), 2026, 5),     # Ago..Dez = 5/12
            (date(2026, 8, 17), 2026, 5),    # Ago (31 dias): 15 dias -> 5/12
            (date(2026, 8, 18), 2026, 4),    # Ago (31 dias): 14 dias -> 4/12
            (date(2026, 11, 16), 2026, 2),   # Nov (30 dias): 15 dias -> Nov + Dez = 2/12
            (date(2026, 11, 17), 2026, 1),   # Nov (30 dias): 14 dias -> só Dez = 1/12
            (date(2026, 12, 17), 2026, 1),   # Dez (31 dias): 15 dias -> 1/12
            (date(2026, 12, 18), 2026, 0),   # Dez (31 dias): 14 dias -> 0/12
            (date(2027, 1, 1), 2026, 0),     # Ano futuro -> 0/12
        ]
        for idx, (admissao, ano, esperado) in enumerate(casos):
            func = self._criar_funcionario(f'Func {idx}', admissao, Decimal('2400.00'))
            self.assertEqual(
                func.avos_decimo_terceiro(ano),
                esperado,
                f'Falhou para admissão {admissao} no ano {ano}',
            )

    def test_primeira_e_segunda_parcela_proporcionais(self):
        """Testa 1ª e 2ª parcela com funcionários de diferentes datas de admissão"""
        # Admitido ano anterior: 12/12 de 2400 = 2400 (1ª=1200, 2ª=1200)
        antigo = self._criar_funcionario('Antigo', date(2024, 3, 1), Decimal('2400.00'))
        # Admitido em 01/08/2026: 5/12 de 2400 = 1000 (1ª=500, 2ª=500)
        agosto = self._criar_funcionario('Agosto', date(2026, 8, 1), Decimal('2400.00'))
        # Admitido em 10/11/2026: usa salário MENSAL integral (3600), 2/12 = 600 (1ª=300, 2ª=300)
        novembro = self._criar_funcionario('Novembro', date(2026, 11, 10), Decimal('3600.00'))

        folha_nov = FolhaService.gerar_folha(11, 2026)
        ev1 = FolhaService.criar_evento_decimo_terceiro(
            folha_nov, '13º Salário - 1ª Parcela', date(2026, 11, 30), parcela=1
        )

        self.assertEqual(ev1.itens.get(funcionario=antigo).valor_lancado, Decimal('1200.00'))
        self.assertEqual(ev1.itens.get(funcionario=agosto).valor_lancado, Decimal('500.00'))
        self.assertEqual(ev1.itens.get(funcionario=novembro).valor_lancado, Decimal('300.00'))
        self.assertEqual(ev1.itens.get(funcionario=novembro).base_calculo, Decimal('3600.00'))
        self.assertIn('5/12 avos', ev1.itens.get(funcionario=agosto).justificativa)
        self.assertEqual(ev1.valor_total, Decimal('2000.00'))

        # Novo contratado em 01/12/2026 (não recebeu 1ª parcela): 1/12 integral = 200.00
        dezembro = self._criar_funcionario('Dezembro', date(2026, 12, 1), Decimal('2400.00'))
        # Contratado em 20/12/2026 (menos de 15 dias em dez): 0/12 -> não entra no 13º
        sem_direito = self._criar_funcionario('Sem Direito', date(2026, 12, 20), Decimal('2400.00'))

        folha_dez = FolhaService.gerar_folha(12, 2026)
        ev2 = FolhaService.criar_evento_decimo_terceiro(
            folha_dez, '13º Salário - 2ª Parcela', date(2026, 12, 20), parcela=2
        )

        self.assertEqual(ev2.itens.get(funcionario=antigo).valor_lancado, Decimal('1200.00'))
        self.assertEqual(ev2.itens.get(funcionario=agosto).valor_lancado, Decimal('500.00'))
        self.assertEqual(ev2.itens.get(funcionario=novembro).valor_lancado, Decimal('300.00'))
        self.assertEqual(ev2.itens.get(funcionario=dezembro).valor_lancado, Decimal('200.00'))
        self.assertFalse(ev2.itens.filter(funcionario=sem_direito).exists())
        self.assertEqual(ev2.valor_total, Decimal('2200.00'))

    def test_segunda_parcela_ajusta_reajuste_salarial(self):
        """Se houve reajuste entre a 1ª e a 2ª parcela, a 2ª parcela paga a diferença"""
        func = self._criar_funcionario('Reajustado', date(2026, 8, 1), Decimal('2400.00'))

        folha_nov = FolhaService.gerar_folha(11, 2026)
        ev1 = FolhaService.criar_evento_decimo_terceiro(
            folha_nov, '13º Salário - 1ª Parcela', date(2026, 11, 30), parcela=1
        )
        # 5/12 de 2400 = 1000 -> 1ª parcela = 500
        self.assertEqual(ev1.itens.get(funcionario=func).valor_lancado, Decimal('500.00'))

        # Reajuste em 01/12/2026 para 3600 -> 5/12 de 3600 = 1500 -> 2ª parcela = 1500 - 500 = 1000
        contrato_ant = func.contratos.first()
        contrato_ant.data_fim = date(2026, 11, 30)
        contrato_ant.save()
        Contrato.objects.create(
            funcionario=func,
            tipo_contrato=self.tipo_contrato,
            data_inicio=date(2026, 12, 1),
            carga_horaria=40,
            salario_mensal=Decimal('3600.00'),
        )

        folha_dez = FolhaService.gerar_folha(12, 2026)
        ev2 = FolhaService.criar_evento_decimo_terceiro(
            folha_dez, '13º Salário - 2ª Parcela', date(2026, 12, 20), parcela=2
        )
        self.assertEqual(ev2.itens.get(funcionario=func).valor_lancado, Decimal('1000.00'))

    def test_segunda_parcela_avulsa_sem_primeira_no_sistema(self):
        """Sem 1ª parcela registrada no ano, 2ª parcela lança os 50% restantes do proporcional"""
        func = self._criar_funcionario('Avulso', date(2026, 8, 1), Decimal('2400.00'))
        folha_dez = FolhaService.gerar_folha(12, 2026)
        ev2 = FolhaService.criar_evento_decimo_terceiro(
            folha_dez, '13º Salário - 2ª Parcela', date(2026, 12, 20), parcela=2
        )
        # 5/12 de 2400 = 1000 -> 50% restante = 500
        self.assertEqual(ev2.itens.get(funcionario=func).valor_lancado, Decimal('500.00'))

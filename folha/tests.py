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
            salario_base=Decimal('6000.00')
        )
        
        self.contrato = Contrato.objects.create(
            funcionario=self.funcionario,
            tipo_contrato=self.tipo_contrato,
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

"""
Testes para o app Funcionários
"""
from django.test import TestCase
from django.core.exceptions import ValidationError
from datetime import date, timedelta
from decimal import Decimal
from validate_docbr import CPF

from core.models import Setor, Funcao, TipoContrato, ProventoDesconto
from funcionarios.models import Funcionario, Contrato, LancamentoFixo, Adiantamento, Ferias


class FuncionarioModelTest(TestCase):
    """Testes para o modelo Funcionario"""

    def setUp(self):
        self.cpf_generator = CPF()
        self.setor = Setor.objects.create(nome='TI')
        self.funcao = Funcao.objects.create(nome='Desenvolvedor')
        
        self.funcionario = Funcionario.objects.create(
            nome_completo='João Silva',
            cpf=self.cpf_generator.generate(),
            data_admissao=date(2023, 1, 1),
            funcao=self.funcao,
            setor=self.setor,
            salario_base=5000.00
        )

    def test_funcionario_creation(self):
        """Testa criação de funcionário"""
        self.assertEqual(self.funcionario.nome_completo, 'João Silva')
        self.assertEqual(self.funcionario.status, 'A')

    def test_cpf_invalido(self):
        """Testa validação de CPF inválido"""
        funcionario = Funcionario(
            nome_completo='Maria Santos',
            cpf='00000000000',
            data_admissao=date.today(),
            funcao=self.funcao,
            setor=self.setor,
            salario_base=3000.00
        )
        with self.assertRaises(ValidationError):
            funcionario.save()

    def test_tempo_empresa(self):
        """Testa cálculo de tempo de empresa"""
        tempo = self.funcionario.tempo_empresa
        self.assertIsNotNone(tempo)
        self.assertIn('anos', tempo)


class ContratoModelTest(TestCase):
    """Testes para o modelo Contrato"""

    def setUp(self):
        self.cpf_generator = CPF()
        setor = Setor.objects.create(nome='TI')
        funcao = Funcao.objects.create(nome='Desenvolvedor')
        self.tipo_contrato = TipoContrato.objects.create(nome='CLT')
        
        self.funcionario = Funcionario.objects.create(
            nome_completo='João Silva',
            cpf=self.cpf_generator.generate(),
            data_admissao=date(2023, 1, 1),
            funcao=funcao,
            setor=setor,
            salario_base=5000.00
        )

    def test_contrato_creation(self):
        """Testa criação de contrato"""
        contrato = Contrato.objects.create(
            funcionario=self.funcionario,
            tipo_contrato=self.tipo_contrato,
            salario_mensal=Decimal('5000.00'),
            data_inicio=date(2023, 1, 1),
            carga_horaria=40
        )
        self.assertEqual(contrato.funcionario, self.funcionario)
        self.assertTrue(contrato.esta_ativo)

    def test_contrato_data_fim_invalida(self):
        """Testa validação de data fim anterior à data início"""
        contrato = Contrato(
            funcionario=self.funcionario,
            tipo_contrato=self.tipo_contrato,
            salario_mensal=Decimal('5000.00'),
            data_inicio=date(2023, 1, 1),
            data_fim=date(2022, 12, 31),
            carga_horaria=40
        )
        with self.assertRaises(ValidationError):
            contrato.save()


class LancamentoFixoModelTest(TestCase):
    """Testes para o modelo LancamentoFixo"""

    def setUp(self):
        self.cpf_generator = CPF()
        setor = Setor.objects.create(nome='TI')
        funcao = Funcao.objects.create(nome='Desenvolvedor')
        
        self.funcionario = Funcionario.objects.create(
            nome_completo='João Silva',
            cpf=self.cpf_generator.generate(),
            data_admissao=date(2023, 1, 1),
            funcao=funcao,
            setor=setor,
            salario_base=5000.00
        )
        
        self.provento = ProventoDesconto.objects.create(
            nome='Vale Transporte',
            codigo_referencia='VT',
            tipo='P',
            impacto='F'
        )

    def test_lancamento_fixo_valor(self):
        """Testa lançamento fixo com valor"""
        lancamento = LancamentoFixo.objects.create(
            funcionario=self.funcionario,
            provento_desconto=self.provento,
            valor=Decimal('200.00'),
            data_inicio=date.today()
        )
        self.assertEqual(lancamento.valor, Decimal('200.00'))
        self.assertTrue(lancamento.esta_ativo)

    def test_lancamento_fixo_percentual(self):
        """Testa lançamento fixo com percentual"""
        provento_percentual = ProventoDesconto.objects.create(
            nome='Bonificação',
            codigo_referencia='BONUS',
            tipo='P',
            impacto='P'
        )
        lancamento = LancamentoFixo.objects.create(
            funcionario=self.funcionario,
            provento_desconto=provento_percentual,
            percentual=Decimal('10.00'),
            data_inicio=date.today()
        )
        self.assertEqual(lancamento.percentual, Decimal('10.00'))


class AdiantamentoModelTest(TestCase):
    """Testes para o modelo Adiantamento"""

    def setUp(self):
        self.cpf_generator = CPF()
        setor = Setor.objects.create(nome='TI')
        funcao = Funcao.objects.create(nome='Desenvolvedor')
        
        self.funcionario = Funcionario.objects.create(
            nome_completo='João Silva',
            cpf=self.cpf_generator.generate(),
            data_admissao=date(2023, 1, 1),
            funcao=funcao,
            setor=setor,
            salario_base=5000.00
        )

    def test_adiantamento_creation(self):
        """Testa criação de adiantamento"""
        adiantamento = Adiantamento.objects.create(
            funcionario=self.funcionario,
            data_adiantamento=date.today(),
            valor=Decimal('1000.00')
        )
        self.assertEqual(adiantamento.status, 'P')
        self.assertEqual(adiantamento.valor, Decimal('1000.00'))

    def test_adiantamento_str(self):
        """Testa representação string"""
        adiantamento = Adiantamento.objects.create(
            funcionario=self.funcionario,
            data_adiantamento=date.today(),
            valor=Decimal('500.00')
        )
        self.assertIn('João Silva', str(adiantamento))
        self.assertIn('500', str(adiantamento))


class FeriasModelTest(TestCase):
    """Testes para o modelo Ferias"""

    def setUp(self):
        self.cpf_generator = CPF()
        self.setor = Setor.objects.create(nome='TI')
        self.funcao = Funcao.objects.create(nome='Desenvolvedor')
        
        self.funcionario = Funcionario.objects.create(
            nome_completo='João Silva',
            cpf=self.cpf_generator.generate(),
            data_admissao=date(2023, 1, 1),
            funcao=self.funcao,
            setor=self.setor,
            salario_base=Decimal('5000.00')
        )

    def test_ferias_creation_and_status_sync(self):
        """Testa criação de férias e sincronização automática do status do funcionário"""
        ferias = Ferias.objects.create(
            funcionario=self.funcionario,
            periodo_aquisitivo_inicio=date(2023, 1, 1),
            periodo_aquisitivo_fim=date(2023, 12, 31),
            data_inicio_gozo=date(2024, 2, 1),
            data_fim_gozo=date(2024, 2, 20),
            status='EG'  # Em Gozo
        )
        self.assertEqual(ferias.dias_corridos, 20)
        self.funcionario.refresh_from_db()
        self.assertEqual(self.funcionario.status, 'F')

        # Ao concluir férias, deve voltar para Ativo
        ferias.status = 'CO'
        ferias.save()
        self.funcionario.refresh_from_db()
        self.assertEqual(self.funcionario.status, 'A')



class HistoricoSalarialTest(TestCase):
    setUp = ContratoModelTest.setUp

    def criar_contrato(self, **kwargs):
        dados = dict(funcionario=self.funcionario, tipo_contrato=self.tipo_contrato,
                     data_inicio=date(2023, 1, 1), carga_horaria=40, salario_mensal=Decimal('5000'))
        dados.update(kwargs)
        return Contrato.objects.create(**dados)

    def test_salario_atual_vem_do_contrato(self):
        self.criar_contrato(salario_mensal=Decimal('7000'))
        self.assertEqual(self.funcionario.salario_atual, Decimal('7000'))
        self.assertEqual(self.funcionario.salario_base, Decimal('5000'))

    def test_sem_contrato_exige_cadastro_para_calculo(self):
        self.assertEqual(self.funcionario.salario_atual, Decimal('0'))
        with self.assertRaises(ValidationError):
            self.funcionario.salario_na_data(date.today())

    def test_salario_e_inicio_protegidos(self):
        contrato = self.criar_contrato()
        contrato.salario_mensal = Decimal('8000')
        with self.assertRaises(ValidationError):
            contrato.save()
        contrato.refresh_from_db()
        contrato.data_inicio = date(2022, 1, 1)
        with self.assertRaises(ValidationError):
            contrato.save()
        contrato.refresh_from_db()
        self.assertEqual(contrato.salario_mensal, Decimal('5000'))

    def test_encerramento_e_novo_valor_preservam_anterior(self):
        contrato = self.criar_contrato()
        contrato.data_fim = date(2024, 8, 31)
        contrato.save()
        self.criar_contrato(data_inicio=date(2024, 9, 1), salario_mensal=Decimal('7000'))
        self.assertEqual(self.funcionario.salario_na_data(date(2024, 8, 15)), Decimal('5000'))
        self.assertEqual(self.funcionario.salario_na_data(date(2024, 9, 15)), Decimal('7000'))
        with self.assertRaises(ValidationError):
            contrato.delete()

    def test_sobreposicao_com_contrato_indeterminado(self):
        self.criar_contrato()
        with self.assertRaises(ValidationError):
            self.criar_contrato(data_inicio=date(2024, 1, 1), data_fim=date(2024, 1, 31))

    def test_formularios_e_tela(self):
        from funcionarios.forms import FuncionarioForm, ContratoForm
        from django.contrib.auth import get_user_model
        from django.urls import reverse
        contrato = self.criar_contrato(salario_mensal=Decimal('7000'))
        self.assertNotIn('salario_base', FuncionarioForm().fields)
        form = ContratoForm(instance=contrato, data={
            'tipo_contrato': self.tipo_contrato.pk, 'salario_mensal': '99999',
            'data_inicio': '2020-01-01', 'data_fim': '', 'carga_horaria': 40,
        })
        self.assertTrue(form.is_valid(), form.errors)
        form.save()
        contrato.refresh_from_db()
        self.assertEqual(contrato.salario_mensal, Decimal('7000'))
        self.assertEqual(contrato.data_inicio, date(2023, 1, 1))
        self.client.force_login(get_user_model().objects.create_user(username='contratos'))
        response = self.client.get(reverse('funcionarios:detail', args=[self.funcionario.pk]))
        self.assertContains(response, 'Salário mensal')
        self.assertContains(response, '7.000,00')
        self.assertNotContains(response, reverse('funcionarios:contrato_delete', args=[contrato.pk]))
        response = self.client.get(reverse('funcionarios:contrato_update', args=[contrato.pk]))
        self.assertContains(response, 'name="salario_mensal"')
        self.assertEqual(self.client.post(reverse('funcionarios:contrato_delete', args=[contrato.pk])).status_code, 302)
        self.assertTrue(Contrato.objects.filter(pk=contrato.pk).exists())

    def test_novo_contrato_exige_valor_nao_negativo(self):
        from funcionarios.forms import ContratoForm
        for valor in ('', '-1'):
            form = ContratoForm(data={'tipo_contrato': self.tipo_contrato.pk,
                                      'salario_mensal': valor, 'data_inicio': '2023-01-01', 'carga_horaria': 40})
            self.assertFalse(form.is_valid())
            self.assertIn('salario_mensal', form.errors)

    def test_migracao_importa_valor_e_preserva_observacoes(self):
        from importlib import import_module
        from django.apps import apps
        from django.db import connection
        from types import SimpleNamespace
        contrato = self.criar_contrato(salario_mensal=Decimal('999'), observacoes='Contrato original')
        migracao = import_module('funcionarios.migrations.0008_contrato_salario_mensal')
        migracao.importar_salarios(apps, SimpleNamespace(connection=connection))
        contrato.refresh_from_db()
        self.assertEqual(contrato.salario_mensal, Decimal('5000'))
        self.assertIn('Contrato original', contrato.observacoes)
        self.assertIn('importado', contrato.observacoes)


    def test_salario_zero_legado_permite_encerramento(self):
        contrato = self.criar_contrato(salario_mensal=Decimal('0'))
        contrato.data_fim = date(2024, 8, 31)
        contrato.save()
        self.assertEqual(contrato.salario_mensal, Decimal('0'))

    def test_contrato_futuro_nao_muda_salario_atual(self):
        from django.utils import timezone
        hoje = timezone.localdate()
        self.criar_contrato(data_fim=hoje)
        futuro = self.criar_contrato(data_inicio=hoje + timedelta(days=1), salario_mensal=Decimal('8000'))
        self.assertEqual(self.funcionario.salario_atual, Decimal('5000'))
        self.assertEqual(self.funcionario.salario_na_data(hoje + timedelta(days=1)), Decimal('8000'))
        futuro.salario_mensal = Decimal('8500')
        futuro.save()
        self.assertEqual(self.funcionario.salario_na_data(hoje + timedelta(days=1)), Decimal('8500'))

    def test_cadastro_de_funcionario_nao_exige_salario(self):
        from funcionarios.forms import FuncionarioForm
        form = FuncionarioForm(data={
            'nome_completo': 'Novo funcionario', 'cpf': CPF().generate(),
            'data_admissao': '2024-01-01', 'funcao': self.funcionario.funcao_id,
            'setor': self.funcionario.setor_id, 'status': 'A', 'participa_folha': True,
            'salario_base': '999999',
        })
        self.assertTrue(form.is_valid(), form.errors)
        funcionario = form.save()
        self.assertEqual(funcionario.salario_base, Decimal('0'))
        self.assertEqual(funcionario.salario_atual, Decimal('0'))


    def test_contrato_vigente_respeita_data_local_na_virada_utc(self):
        from datetime import datetime, timezone as tz
        from django.utils import timezone
        from unittest.mock import patch
        self.criar_contrato(data_fim=date(2026, 12, 15))
        self.criar_contrato(data_inicio=date(2026, 12, 16), salario_mensal=Decimal('8000'))
        with timezone.override('America/Fortaleza'), patch('django.utils.timezone.now', return_value=datetime(2026, 12, 16, 2, 0, tzinfo=tz.utc)):
            self.assertEqual(self.funcionario.salario_atual, Decimal('5000'))

"""
Modelos relacionados a Funcionários, Contratos, Lançamentos Fixos, Adiantamentos e Férias
"""
from django.db import models
from django.core.validators import MinValueValidator
from django.core.exceptions import ValidationError
from django.utils import timezone
from validate_docbr import CPF
from datetime import date, timedelta
from decimal import Decimal
import calendar
from dateutil.relativedelta import relativedelta

from core.models import TimeStampedModel, Setor, Funcao, TipoContrato, ProventoDesconto


class Funcionario(TimeStampedModel):
    """Cadastro de funcionários"""
    
    STATUS_CHOICES = [
        ('A', 'Ativo'),
        ('I', 'Inativo'),
        ('F', 'Férias'),
        ('L', 'Licença'),
    ]
    
    nome_completo = models.CharField('Nome Completo', max_length=200)
    cpf = models.CharField('CPF', max_length=14, unique=True)
    foto = models.ImageField('Foto', upload_to='funcionarios/fotos/', blank=True, null=True)
    data_nascimento = models.DateField('Data de Nascimento', null=True, blank=True)
    email = models.EmailField('E-mail', blank=True)
    telefone = models.CharField('Telefone', max_length=20, blank=True)
    endereco = models.TextField('Endereço', blank=True)
    chave_pix = models.CharField('Chave PIX', max_length=200, blank=True, help_text='CPF, E-mail, Telefone ou Chave Aleatória')
    
    data_admissao = models.DateField('Data de Admissão')
    funcao = models.ForeignKey(
        Funcao,
        on_delete=models.PROTECT,
        verbose_name='Função',
        related_name='funcionarios'
    )
    setor = models.ForeignKey(
        Setor,
        on_delete=models.PROTECT,
        verbose_name='Setor',
        related_name='funcionarios'
    )
    salario_base = models.DecimalField(
        'Salário Base',
        max_digits=10,
        decimal_places=2,
        validators=[MinValueValidator(0)],
        default=Decimal('0.00'),
        editable=False,
        help_text='Valor legado. O salário é definido pelos contratos.'
    )
    status = models.CharField('Status', max_length=1, choices=STATUS_CHOICES, default='A')
    participa_folha = models.BooleanField(
        'Participa da Folha de Pagamento',
        default=True,
        help_text='Desmarque para funcionários que não devem aparecer na folha (ex: sócios, consultores externos)'
    )
    
    # Hierarquia
    superior = models.ForeignKey(
        'self',
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        verbose_name='Superior/Responsável',
        related_name='subordinados',
        help_text='Funcionário responsável direto por este colaborador'
    )
    
    observacoes = models.TextField('Observações', blank=True)

    class Meta:
        verbose_name = 'Funcionário'
        verbose_name_plural = 'Funcionários'
        ordering = ['nome_completo']

    def __str__(self):
        return f"{self.nome_completo} - {self.cpf}"

    def clean(self):
        """Validação do CPF"""
        cpf_validator = CPF()
        cpf_limpo = ''.join(filter(str.isdigit, self.cpf))
        
        if not cpf_validator.validate(cpf_limpo):
            raise ValidationError({'cpf': 'CPF inválido'})
        
        # Formata o CPF
        self.cpf = cpf_validator.mask(cpf_limpo)

    def save(self, *args, **kwargs):
        self.full_clean()
        super().save(*args, **kwargs)

    @property
    def contrato_ativo(self):
        """Retorna o contrato ativo do funcionário"""
        return self.contratos.filter(
            data_inicio__lte=timezone.now().date(),
            data_fim__isnull=True
        ).first() or self.contratos.filter(
            data_inicio__lte=timezone.now().date(),
            data_fim__gte=timezone.now().date()
        ).first()

    def contratos_no_periodo(self, inicio, fim):
        contratos = list(self.contratos.filter(data_inicio__lte=fim).filter(
            models.Q(data_fim__isnull=True) | models.Q(data_fim__gte=inicio)
        ).order_by('data_inicio', 'pk'))
        for anterior, atual in zip(contratos, contratos[1:]):
            if anterior.data_fim is None or anterior.data_fim >= atual.data_inicio:
                raise ValidationError(f'{self.nome_completo}: existem contratos sobrepostos no período. Revise as datas dos contratos.')
        return contratos

    def salario_na_data(self, referencia):
        contratos = self.contratos_no_periodo(referencia, referencia)
        if not contratos:
            raise ValidationError(f'{self.nome_completo}: cadastre um contrato vigente em {referencia:%d/%m/%Y} com salário mensal.')
        return contratos[0].salario_mensal

    @property
    def salario_atual(self):
        contrato = self.contrato_ativo
        return contrato.salario_mensal if contrato else Decimal('0.00')

    def salario_competencia(self, mes, ano):
        dias_mes = calendar.monthrange(ano, mes)[1]
        inicio, fim = date(ano, mes, 1), date(ano, mes, dias_mes)
        contratos = self.contratos_no_periodo(inicio, fim)
        if not contratos:
            raise ValidationError(f'{self.nome_completo}: nenhum contrato vigente em {mes:02d}/{ano}.')
        total = sum(((c.salario_mensal * Decimal(
            (min(c.data_fim or fim, fim) - max(c.data_inicio, inicio)).days + 1
        ) / Decimal(dias_mes)).quantize(Decimal('0.01')) for c in contratos), Decimal('0.00'))
        return total.quantize(Decimal('0.01'))

    def avos_decimo_terceiro(self, ano: int) -> int:
        """
        Calcula os avos (0 a 12) do 13º salário no ano de referência com base na data de admissão.
        Regra CLT (Lei 4.090/1962): conta como 1/12 cada mês do ano (Jan–Dez) com 15 ou mais dias trabalhados.
        """
        if not self.data_admissao or self.data_admissao.year > ano:
            return 0
        if self.data_admissao.year < ano:
            return 12

        avos = 0
        for mes in range(self.data_admissao.month, 13):
            dias_mes = calendar.monthrange(ano, mes)[1]
            inicio_mes = date(ano, mes, 1)
            fim_mes = date(ano, mes, dias_mes)
            inicio_efetivo = max(inicio_mes, self.data_admissao)
            dias_trabalhados = (fim_mes - inicio_efetivo).days + 1
            if dias_trabalhados >= 15:
                avos += 1
        return avos

    @property
    def tempo_empresa(self):
        """Calcula o tempo de empresa em anos, meses e dias"""
        hoje = date.today()
        delta = relativedelta(hoje, self.data_admissao)
        return f"{delta.years} anos, {delta.months} meses, {delta.days} dias"
    
    def get_subordinados_diretos(self):
        """Retorna os subordinados diretos deste funcionário"""
        return self.subordinados.filter(status='A')
    
    def get_todos_subordinados(self):
        """Retorna todos os subordinados (recursivo) deste funcionário"""
        subordinados = list(self.subordinados.filter(status='A'))
        for subordinado in list(subordinados):
            subordinados.extend(subordinado.get_todos_subordinados())
        return subordinados
    
    def get_hierarquia_superior(self):
        """Retorna a cadeia hierárquica superior (até o topo)"""
        hierarquia = []
        atual = self.superior
        while atual:
            hierarquia.append(atual)
            atual = atual.superior
        return hierarquia
    
    def is_chefe(self):
        """Verifica se o funcionário é chefe de algum setor"""
        return hasattr(self, 'setor_chefiado') and self.setor_chefiado is not None
    
    def get_nivel_hierarquico(self):
        """Retorna o nível hierárquico (0 = topo, sem superior)"""
        nivel = 0
        atual = self.superior
        while atual:
            nivel += 1
            atual = atual.superior
        return nivel


class Contrato(TimeStampedModel):
    """Contratos de trabalho dos funcionários"""
    salario_mensal = models.DecimalField(
        'Salário mensal (R$)', max_digits=10, decimal_places=2,
        validators=[MinValueValidator(Decimal('0.00'))],
        help_text='Valor mensal válido durante a vigência deste contrato.',
    )
    funcionario = models.ForeignKey(
        Funcionario,
        on_delete=models.CASCADE,
        verbose_name='Funcionário',
        related_name='contratos'
    )
    tipo_contrato = models.ForeignKey(
        TipoContrato,
        on_delete=models.PROTECT,
        verbose_name='Tipo de Contrato',
        related_name='contratos'
    )
    data_inicio = models.DateField('Data de Início')
    data_fim = models.DateField('Data de Fim', null=True, blank=True)
    carga_horaria = models.IntegerField(
        'Carga Horária (horas/semana)',
        validators=[MinValueValidator(1)]
    )
    
    observacoes = models.TextField('Observações', blank=True)

    class Meta:
        verbose_name = 'Contrato'
        verbose_name_plural = 'Contratos'
        ordering = ['-data_inicio']

    def __str__(self):
        if hasattr(self, 'funcionario') and self.funcionario:
            return f"{self.funcionario.nome_completo} - {self.tipo_contrato.nome}"
        return f"Contrato - {self.tipo_contrato.nome if hasattr(self, 'tipo_contrato') and self.tipo_contrato else 'Novo'}"

    def clean(self):
        """Valida que não existe outro contrato ativo no mesmo período"""
        if not self.data_inicio:
            return
        if self.pk:
            anterior = Contrato.objects.get(pk=self.pk)
            if anterior.historico_protegido:
                for campo in ('salario_mensal', 'data_inicio', 'funcionario_id'):
                    if getattr(anterior, campo) != getattr(self, campo):
                        raise ValidationError('O salário, o funcionário e a data de início de um contrato já iniciado não podem ser alterados. Encerre sua vigência e cadastre um novo contrato.')
        if self.data_fim and self.data_fim < self.data_inicio:
            raise ValidationError('Data de fim não pode ser anterior à data de início')
        
        # Só valida sobreposição se o funcionário já foi atribuído
        if not hasattr(self, 'funcionario') or self.funcionario is None:
            return
        
        # Verifica sobreposição de contratos
        contratos_sobrepostos = Contrato.objects.filter(
            funcionario=self.funcionario
        ).exclude(pk=self.pk)
        
        if self.data_fim:
            contratos_sobrepostos = contratos_sobrepostos.filter(data_inicio__lte=self.data_fim)
        if contratos_sobrepostos.filter(
            models.Q(data_fim__isnull=True) | models.Q(data_fim__gte=self.data_inicio)
        ).exists():
            raise ValidationError('Já existe um contrato ativo para este funcionário neste período. Encerre o contrato anterior antes de iniciar outro.')

    def save(self, *args, **kwargs):
        self.full_clean()
        super().save(*args, **kwargs)

    @property
    def historico_protegido(self):
        return bool(self.pk and (self.data_inicio <= timezone.localdate() or self.folhas.exists()))

    def delete(self, *args, **kwargs):
        if self.historico_protegido:
            raise ValidationError('Contratos já iniciados ou utilizados em folhas devem ser preservados. Informe a data de fim para encerrar a vigência.')
        return super().delete(*args, **kwargs)

    @property
    def esta_ativo(self):
        """Verifica se o contrato está ativo"""
        hoje = date.today()
        if self.data_fim:
            return self.data_inicio <= hoje <= self.data_fim
        return self.data_inicio <= hoje


class LancamentoFixo(TimeStampedModel):
    """Lançamentos fixos recorrentes na folha de pagamento"""
    
    funcionario = models.ForeignKey(
        Funcionario,
        on_delete=models.CASCADE,
        verbose_name='Funcionário',
        related_name='lancamentos_fixos'
    )
    provento_desconto = models.ForeignKey(
        ProventoDesconto,
        on_delete=models.PROTECT,
        verbose_name='Provento/Desconto'
    )
    valor = models.DecimalField(
        'Valor',
        max_digits=10,
        decimal_places=2,
        null=True,
        blank=True,
        validators=[MinValueValidator(0)],
        help_text='Preencher se o impacto for Valor Fixo'
    )
    percentual = models.DecimalField(
        'Percentual',
        max_digits=5,
        decimal_places=2,
        null=True,
        blank=True,
        validators=[MinValueValidator(0)],
        help_text='Preencher se o impacto for Percentual da Base'
    )
    data_inicio = models.DateField('Data de Início')
    data_fim = models.DateField(
        'Data de Fim',
        null=True,
        blank=True,
        help_text='Deixar em branco para lançamento permanente'
    )
    observacoes = models.TextField('Observações', blank=True)

    class Meta:
        verbose_name = 'Lançamento Fixo'
        verbose_name_plural = 'Lançamentos Fixos'
        ordering = ['-data_inicio']

    def __str__(self):
        return f"{self.funcionario.nome_completo} - {self.provento_desconto.nome}"

    def clean(self):
        """Validações do lançamento"""
        if self.data_fim and self.data_fim < self.data_inicio:
            raise ValidationError('Data de fim não pode ser anterior à data de início')
        
        # Valida que foi preenchido valor OU percentual
        if not self.valor and not self.percentual:
            raise ValidationError('Informe o valor fixo ou o percentual')
        
        if self.valor and self.percentual:
            raise ValidationError('Informe apenas valor fixo OU percentual, não ambos')

    def save(self, *args, **kwargs):
        self.full_clean()
        super().save(*args, **kwargs)

    @property
    def esta_ativo(self):
        """Verifica se o lançamento está ativo"""
        hoje = date.today()
        if self.data_fim:
            return self.data_inicio <= hoje <= self.data_fim
        return self.data_inicio <= hoje


class AdiantamentoQuerySet(models.QuerySet):
    def sem_vinculo(self):
        """Descontados antigos sem evento de origem nem desconto em folha."""
        return self.filter(
            status='D', evento_pagamento__isnull=True, itens_desconto__isnull=True,
        )

    def para_exibicao(self):
        """Preserva lançamentos manuais e pendentes; separa órfãos antigos."""
        return self.exclude(pk__in=self.sem_vinculo().values('pk'))


class Adiantamento(TimeStampedModel):
    """Adiantamentos salariais"""

    objects = AdiantamentoQuerySet.as_manager()

    evento_pagamento = models.ForeignKey(
        'folha.EventoPagamento',
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='adiantamentos',
        verbose_name='Evento de origem',
    )
    
    STATUS_CHOICES = [
        ('P', 'Pendente'),
        ('D', 'Descontado'),
        ('C', 'Cancelado'),
    ]
    
    funcionario = models.ForeignKey(
        Funcionario,
        on_delete=models.CASCADE,
        verbose_name='Funcionário',
        related_name='adiantamentos'
    )
    data_adiantamento = models.DateField('Data do Adiantamento')
    valor = models.DecimalField(
        'Valor',
        max_digits=10,
        decimal_places=2,
        validators=[MinValueValidator(0.01)]
    )
    status = models.CharField('Status', max_length=1, choices=STATUS_CHOICES, default='P')
    pago = models.BooleanField('Pago', default=False)
    data_pagamento = models.DateField('Data do Pagamento', null=True, blank=True)
    observacoes = models.TextField('Observações', blank=True)

    class Meta:
        verbose_name = 'Adiantamento'
        verbose_name_plural = 'Adiantamentos'
        ordering = ['-data_adiantamento']

    def __str__(self):
        return f"{self.funcionario.nome_completo} - R$ {self.valor} em {self.data_adiantamento}"


class Ferias(TimeStampedModel):
    """Controle de férias dos funcionários"""
    
    STATUS_CHOICES = [
        ('PR', 'Programada'),
        ('EG', 'Em Gozo'),
        ('CO', 'Concluída'),
        ('CA', 'Cancelada'),
    ]
    
    funcionario = models.ForeignKey(
        Funcionario,
        on_delete=models.CASCADE,
        verbose_name='Funcionário',
        related_name='ferias'
    )
    periodo_aquisitivo_inicio = models.DateField('Início do Período Aquisitivo')
    periodo_aquisitivo_fim = models.DateField('Fim do Período Aquisitivo')
    data_inicio_gozo = models.DateField('Início do Gozo')
    data_fim_gozo = models.DateField('Fim do Gozo')
    dias_corridos = models.IntegerField('Dias Corridos', default=30)
    status = models.CharField('Status', max_length=2, choices=STATUS_CHOICES, default='PR')
    observacoes = models.TextField('Observações', blank=True)

    class Meta:
        verbose_name = 'Férias'
        verbose_name_plural = 'Férias'
        ordering = ['-data_inicio_gozo']

    def __str__(self):
        return f"{self.funcionario.nome_completo} - {self.data_inicio_gozo} a {self.data_fim_gozo}"

    @property
    def periodo_inicio(self):
        """Alias para periodo_aquisitivo_inicio"""
        return self.periodo_aquisitivo_inicio

    @property
    def periodo_fim(self):
        """Alias para periodo_aquisitivo_fim"""
        return self.periodo_aquisitivo_fim

    @property
    def valor_dia(self):
        """Valor da diária de salário"""
        from decimal import Decimal
        if not self.funcionario_id or not self.data_inicio_gozo:
            return Decimal('0.00')
        return (self.funcionario.salario_na_data(self.data_inicio_gozo) / Decimal('30')).quantize(Decimal('0.01'))

    @property
    def valor_ferias(self):
        """Valor proporcional dos dias de férias"""
        from decimal import Decimal
        if not self.dias_corridos:
            return Decimal('0.00')
        return (self.valor_dia * Decimal(str(self.dias_corridos))).quantize(Decimal('0.01'))

    @property
    def valor_terco(self):
        """Valor do 1/3 Constitucional de férias"""
        from decimal import Decimal
        return (self.valor_ferias / Decimal('3')).quantize(Decimal('0.01'))

    @property
    def total_bruto(self):
        """Total bruto das férias (Férias + 1/3)"""
        return self.valor_ferias + self.valor_terco

    @property
    def data_limite_pagamento(self):
        """Data limite legal de pagamento (2 dias antes do início do gozo)"""
        if self.data_inicio_gozo:
            from datetime import timedelta
            return self.data_inicio_gozo - timedelta(days=2)
        return None

    def clean(self):
        """Validações"""
        if self.data_inicio_gozo and self.data_fim_gozo:
            if self.data_inicio_gozo > self.data_fim_gozo:
                raise ValidationError('Data de início não pode ser posterior à data de fim')
            delta = (self.data_fim_gozo - self.data_inicio_gozo).days + 1
            self.dias_corridos = delta
        
        if self.periodo_aquisitivo_inicio and self.periodo_aquisitivo_fim:
            if self.periodo_aquisitivo_inicio > self.periodo_aquisitivo_fim:
                raise ValidationError('Período aquisitivo inválido')

    def sincronizar_status_funcionario(self):
        """Atualiza o status do funcionário de acordo com o gozo de férias"""
        if not self.funcionario_id:
            return
        
        hoje = timezone.now().date()
        # Se as férias estão em gozo ou se a data de hoje está dentro do período de gozo com status EG
        if self.status == 'EG' or (self.data_inicio_gozo and self.data_fim_gozo and self.data_inicio_gozo <= hoje <= self.data_fim_gozo and self.status != 'CA'):
            if self.funcionario.status != 'F':
                self.funcionario.status = 'F'
                self.funcionario.save(update_fields=['status'])
        elif self.status in ['CO', 'CA']:
            # Se não tem outras férias em gozo hoje, volta para Ativo
            outras_em_gozo = Ferias.objects.filter(
                funcionario=self.funcionario,
                status='EG'
            ).exclude(pk=self.pk).exists()
            if not outras_em_gozo and self.funcionario.status == 'F':
                self.funcionario.status = 'A'
                self.funcionario.save(update_fields=['status'])

    def save(self, *args, **kwargs):
        self.full_clean()
        super().save(*args, **kwargs)
        self.sincronizar_status_funcionario()

    def delete(self, *args, **kwargs):
        funcionario = self.funcionario
        super().delete(*args, **kwargs)
        if funcionario and funcionario.status == 'F':
            outras_em_gozo = Ferias.objects.filter(
                funcionario=funcionario,
                status='EG'
            ).exists()
            if not outras_em_gozo:
                funcionario.status = 'A'
                funcionario.save(update_fields=['status'])

    @classmethod
    def calcular_periodo_aquisitivo(cls, data_admissao):
        """Calcula o período aquisitivo baseado na data de admissão"""
        hoje = date.today()
        anos_completos = (hoje - data_admissao).days // 365
        
        inicio = data_admissao + relativedelta(years=anos_completos)
        fim = inicio + relativedelta(years=1) - timedelta(days=1)
        
        return inicio, fim

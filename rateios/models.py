from decimal import Decimal

from django.conf import settings
from django.core.validators import MinValueValidator, MaxValueValidator
from django.db import models

from core.models import TimeStampedModel


class PlanoRateio(TimeStampedModel):
    nome = models.CharField('Nome', max_length=100, unique=True)
    provento = models.ForeignKey('core.ProventoDesconto', on_delete=models.PROTECT,
                                verbose_name='Provento na folha')
    ativo = models.BooleanField('Ativo', default=True)
    situacoes = models.JSONField(default=list)

    class Meta:
        ordering = ['nome']

    def __str__(self):
        return self.nome


class GrupoRateio(models.Model):
    plano = models.ForeignKey(PlanoRateio, on_delete=models.CASCADE, related_name='grupos')
    nome = models.CharField('Grupo', max_length=100)
    percentual = models.DecimalField('Percentual do valor total', max_digits=5, decimal_places=2,
                                    validators=[MinValueValidator(Decimal('0.01')), MaxValueValidator(100)])
    funcoes = models.ManyToManyField('core.Funcao', verbose_name='Funções')
    setores = models.ManyToManyField('core.Setor', blank=True, verbose_name='Setores (opcional)')

    class Meta:
        ordering = ['pk']


class AplicacaoRateio(TimeStampedModel):
    plano = models.ForeignKey(PlanoRateio, on_delete=models.PROTECT, related_name='aplicacoes')
    folha = models.ForeignKey('folha.FolhaPagamento', null=True, on_delete=models.SET_NULL)
    evento = models.OneToOneField('folha.EventoPagamento', null=True, on_delete=models.SET_NULL)
    mes = models.PositiveSmallIntegerField()
    ano = models.PositiveSmallIntegerField()
    valor_base = models.DecimalField(max_digits=10, decimal_places=2)
    total_distribuido = models.DecimalField(max_digits=10, decimal_places=2)
    saldo_nao_distribuido = models.DecimalField(max_digits=10, decimal_places=2)
    snapshot = models.JSONField()
    usuario = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL)

    class Meta:
        ordering = ['-ano', '-mes', '-pk']
        constraints = [models.UniqueConstraint(fields=['plano', 'ano', 'mes'], name='rateio_unico_por_competencia')]


class ParcelaRateio(models.Model):
    aplicacao = models.ForeignKey(AplicacaoRateio, on_delete=models.CASCADE, related_name='parcelas')
    item = models.OneToOneField('folha.ItemFolha', null=True, on_delete=models.SET_NULL)
    funcionario_nome = models.CharField(max_length=200)
    grupo_nome = models.CharField(max_length=100)
    valor = models.DecimalField(max_digits=10, decimal_places=2)

    class Meta:
        ordering = ['pk']

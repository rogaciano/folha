import unicodedata

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import ValidationError
from django.db import transaction
from django.forms import inlineformset_factory
from django.shortcuts import get_object_or_404, redirect, render

from core.models import Funcao, ProventoDesconto
from .models import PlanoRateio, GrupoRateio, AplicacaoRateio
from .forms import PlanoForm, GrupoForm, GruposBaseFormSet, GruposFormSet, AplicarForm
from .services import calcular_previa, token_previa, aplicar_rateio


@login_required
def lista(request):
    return render(request, 'rateios/lista.html', {
        'planos': PlanoRateio.objects.prefetch_related('grupos__funcoes', 'grupos__setores'),
        'aplicacoes': AplicacaoRateio.objects.select_related('plano')[:30],
    })


def grupos_iniciais():
    def normalizar(nome):
        return ''.join(c for c in unicodedata.normalize('NFKD', nome.lower()) if c.isalnum())
    funcoes = {normalizar(f.nome): f.pk for f in Funcao.objects.all()}
    return [
        {'nome': 'Suporte Sênior e Pleno', 'percentual': 40,
         'funcoes': [funcoes[n] for n in ('suportesenior', 'suportepleno') if n in funcoes]},
        {'nome': 'Gerência', 'percentual': 20, 'funcoes': [funcoes['gerente']] if 'gerente' in funcoes else []},
    ]


@login_required
def editar(request, pk=None):
    plano = get_object_or_404(PlanoRateio, pk=pk) if pk else PlanoRateio()
    form = PlanoForm(request.POST or None, instance=plano, initial={'nome': 'Distribuição mensal'} if not pk else None)
    formset_class = GruposFormSet if pk or request.method == 'POST' else inlineformset_factory(
        PlanoRateio, GrupoRateio, form=GrupoForm, formset=GruposBaseFormSet, extra=3,
        can_delete=True, max_num=20, validate_max=True)
    grupos = formset_class(request.POST or None, instance=plano, prefix='grupos',
                          initial=grupos_iniciais() if not pk and request.method == 'GET' else None)
    if request.method == 'POST':
        valido = form.is_valid()
        grupos_validos = grupos.is_valid()
        if valido and grupos_validos:
            try:
                with transaction.atomic():
                    if plano.pk:
                        PlanoRateio.objects.select_for_update().get(pk=plano.pk)
                    plano = form.save(commit=False)
                    if not plano.provento_id:
                        plano.provento, _ = ProventoDesconto.objects.get_or_create(
                            codigo_referencia='RATEIO_MENSAL',
                            defaults={'nome': 'Rateio Mensal', 'tipo': 'P', 'impacto': 'F'},
                        )
                    if not plano.provento.ativo or plano.provento.tipo != 'P' or plano.provento.impacto != 'F':
                        raise ValidationError('Escolha um provento ativo de valor fixo.')
                    plano.save()
                    grupos.instance = plano
                    grupos.save()
                messages.success(request, 'Regras salvas. Agora informe o valor do mês para conferir a prévia.')
                return redirect('rateios:aplicar', pk=plano.pk)
            except ValidationError as e:
                form.add_error(None, e)
    return render(request, 'rateios/form.html', {'form': form, 'grupos': grupos, 'plano': plano})


@login_required
def aplicar(request, pk):
    plano = get_object_or_404(PlanoRateio.objects.select_related('provento'), pk=pk)
    form = AplicarForm(request.POST or None)
    previsao, token = None, None
    if request.method == 'POST' and form.is_valid():
        try:
            dados = form.cleaned_data
            evento = dados['evento']
            folha = evento.folha_pagamento
            if request.POST.get('acao') == 'confirmar':
                aplicacao = aplicar_rateio(plano, folha, dados['valor_base'],
                                           request.POST.get('token', ''), request.user, evento=evento)
                messages.success(request, 'Rateio aplicado na folha. O saldo não distribuído foi preservado no histórico.')
                return redirect('rateios:historico', pk=aplicacao.pk)
            previsao = calcular_previa(plano, folha, dados['valor_base'], evento=evento)
            token = token_previa(previsao)
        except ValidationError as e:
            form.add_error(None, e)
    return render(request, 'rateios/aplicar.html', {'plano': plano, 'form': form, 'previsao': previsao, 'token': token})


@login_required
def historico(request, pk):
    aplicacao = get_object_or_404(AplicacaoRateio.objects.select_related('usuario'), pk=pk)
    return render(request, 'rateios/historico.html', {
        'aplicacao': aplicacao, 'previsao': aplicacao.snapshot,
        'itens_removidos': aplicacao.parcelas.filter(item__isnull=True).count(),
    })

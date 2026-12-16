from decimal import Decimal
from django import forms
from django.forms import BaseInlineFormSet, inlineformset_factory
from core.models import ProventoDesconto, Funcao, Setor
from folha.models import EventoPagamento
from .models import PlanoRateio, GrupoRateio


class PlanoForm(forms.ModelForm):
    situacoes = forms.MultipleChoiceField(
        label='Situações dos funcionários', choices=[('A', 'Ativo'), ('F', 'Férias'), ('L', 'Licença')],
        initial=['A'], widget=forms.CheckboxSelectMultiple,
    )
    provento = forms.ModelChoiceField(
        label='Provento na folha', required=False,
        queryset=ProventoDesconto.objects.filter(ativo=True, tipo='P', impacto='F'),
        help_text='Em branco, será usado o provento Rateio Mensal.',
    )

    class Meta:
        model = PlanoRateio
        fields = ['nome', 'provento', 'situacoes', 'ativo']

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if not self.instance.pk and not self.is_bound:
            self.initial['situacoes'] = ['A']


class GrupoForm(forms.ModelForm):
    class Meta:
        model = GrupoRateio
        fields = ['nome', 'percentual', 'funcoes', 'setores']
        widgets = {'funcoes': forms.CheckboxSelectMultiple, 'setores': forms.CheckboxSelectMultiple}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['funcoes'].queryset = Funcao.objects.all()
        self.fields['setores'].queryset = Setor.objects.all()
        self.fields['setores'].help_text = 'Sem seleção, inclui todos os setores.'


class GruposBaseFormSet(BaseInlineFormSet):
    def clean(self):
        super().clean()
        if any(self.errors):
            return
        total, quantidade, usadas = Decimal('0'), 0, set()
        for form in self.forms:
            dados = form.cleaned_data
            if not dados or dados.get('DELETE'):
                continue
            quantidade += 1
            total += dados['percentual']
            funcoes = {f.pk for f in dados['funcoes']}
            if usadas & funcoes:
                raise forms.ValidationError('A mesma função não pode aparecer em mais de um grupo.')
            usadas.update(funcoes)
        if not quantidade:
            raise forms.ValidationError('Cadastre pelo menos um grupo.')
        if total > 100:
            raise forms.ValidationError('A soma dos percentuais não pode ultrapassar 100%. O restante fica sem distribuir.')


GruposFormSet = inlineformset_factory(
    PlanoRateio, GrupoRateio, form=GrupoForm, formset=GruposBaseFormSet,
    extra=1, can_delete=True, max_num=20, validate_max=True,
)


class AplicarForm(forms.Form):
    evento = forms.ModelChoiceField(
        label='Evento de destino (ex.: Pagamento Final)',
        queryset=EventoPagamento.objects.filter(status='R', folha_pagamento__status='R').exclude(tipo_evento='AD').select_related('folha_pagamento'),
        help_text='Selecione um evento existente da competência. Os valores serão somados aos lançamentos dele.',
    )
    valor_base = forms.DecimalField(label='Valor total do mês (R$)', min_value=Decimal('.01'),
                                    max_digits=10, decimal_places=2)

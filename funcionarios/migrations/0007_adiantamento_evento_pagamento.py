from django.db import migrations, models
import django.db.models.deletion


def vincular_adiantamentos(apps, schema_editor):
    """Recupera apenas vínculos comprovados por descontos na mesma folha.

    Data e descrição sozinhas não bastam: folhas excluídas deixam registros
    com os mesmos dados. Casos sem evidência ou ambíguos ficam preservados.
    """
    alias = schema_editor.connection.alias
    Adiantamento = apps.get_model('funcionarios', 'Adiantamento')
    Evento = apps.get_model('folha', 'EventoPagamento')
    Item = apps.get_model('folha', 'ItemFolha')
    for ad in Adiantamento.objects.using(alias).all().iterator():
        folhas = Item.objects.using(alias).filter(
            adiantamento_origem_id=ad.pk, funcionario_id=ad.funcionario_id,
        ).values_list('folha_pagamento_id', flat=True)
        eventos = list(Evento.objects.using(alias).filter(
            folha_pagamento_id__in=folhas, tipo_evento='AD',
            data_evento=ad.data_adiantamento, descricao=ad.observacoes,
        ).values_list('pk', flat=True))
        if len(eventos) == 1:
            Adiantamento.objects.using(alias).filter(pk=ad.pk).update(evento_pagamento_id=eventos[0])


class Migration(migrations.Migration):
    dependencies = [
        ('funcionarios', '0006_alter_contrato_tipo_contrato'),
        ('folha', '0005_itemfolha_data_pagamento_itemfolha_pago'),
    ]
    operations = [
        migrations.AddField(
            model_name='adiantamento', name='evento_pagamento',
            field=models.ForeignKey(
                to='folha.eventopagamento', null=True, blank=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name='adiantamentos', verbose_name='Evento de origem',
            ),
        ),
        migrations.RunPython(vincular_adiantamentos, migrations.RunPython.noop),
    ]

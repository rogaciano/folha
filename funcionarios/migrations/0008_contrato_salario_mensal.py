from decimal import Decimal

from django.core.validators import MinValueValidator
from django.db import migrations, models


def importar_salarios(apps, schema_editor):
    Contrato = apps.get_model('funcionarios', 'Contrato')
    alias = schema_editor.connection.alias
    nota = 'Salário mensal importado do cadastro do funcionário. O sistema anterior não registrava valores por contrato.'
    for contrato in Contrato.objects.using(alias).select_related('funcionario').iterator():
        Contrato.objects.using(alias).filter(pk=contrato.pk).update(
            salario_mensal=contrato.funcionario.salario_base,
            observacoes='\n'.join(filter(None, [contrato.observacoes, nota])),
        )


class Migration(migrations.Migration):
    dependencies = [('funcionarios', '0007_adiantamento_evento_pagamento')]
    operations = [
        migrations.AddField(
            model_name='contrato', name='salario_mensal',
            field=models.DecimalField(max_digits=10, decimal_places=2, null=True),
        ),
        migrations.RunPython(importar_salarios, migrations.RunPython.noop),
        migrations.AlterField(
            model_name='contrato', name='salario_mensal',
            field=models.DecimalField(
                'Salário mensal (R$)', max_digits=10, decimal_places=2,
                validators=[MinValueValidator(Decimal('0.00'))],
                help_text='Valor mensal válido durante a vigência deste contrato.',
            ),
        ),
        migrations.AlterField(
            model_name='funcionario', name='salario_base',
            field=models.DecimalField(
                'Salário Base', max_digits=10, decimal_places=2,
                validators=[MinValueValidator(0)], default=Decimal('0.00'),
                editable=False, help_text='Valor legado. O salário é definido pelos contratos.',
            ),
        ),
    ]

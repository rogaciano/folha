# Salário por contrato

O salário mensal passa a ser informado no contrato. O cadastro do funcionário,
a lista de funcionários e o painel exibem o valor do contrato vigente hoje.
O antigo campo `Funcionario.salario_base` fica preservado para compatibilidade
e importação, sem edição nos formulários e sem uso nos cálculos da folha.

## Mudança salarial

1. Edite o contrato anterior e informe seu último dia de vigência.
2. Cadastre um novo contrato, começando no dia seguinte, com o novo salário.

Contratos iniciados ou vinculados a folhas não permitem alterar salário,
funcionário ou data de início, nem exclusão pela aplicação. É possível editar
o encerramento e as informações complementares. Contratos futuros ainda não
usados em folhas podem ser corrigidos ou excluídos.

## Cálculo

- A folha considera apenas os contratos que intersectam a competência.
- Sem férias, cada parcela é salário mensal × dias de vigência no mês ÷ dias
  corridos do mês. Cada parcela é arredondada a centavos e os valores são somados.
- Exemplo: setembro com 15 dias a R$ 6.000,00 e 15 dias a R$ 9.000,00 resulta
  em R$ 3.000,00 + R$ 4.500,00 = R$ 7.500,00.
- Lançamentos percentuais na folha usam a base mensal proporcional.
- Adiantamentos percentuais usam o salário vigente na data do adiantamento.
- A rotina de férias mantém sua base de 30 dias e passa a considerar os valores
  dos contratos. Esta alteração não redefine regras tributárias ou trabalhistas.
- Contratos sobrepostos impedem o cálculo e precisam ter suas datas revisadas.
- Folhas já geradas mantêm os itens e totais registrados; cadastrar outro
  contrato não recalcula essas folhas.

## Atualização do servidor sem Docker

Faça backup do banco do servidor antes de atualizar. Na pasta do projeto:

```bash
source venv/bin/activate
git pull --ff-only origin main
python manage.py migrate --settings=config.settings.production
```

Depois reinicie o serviço que executa a aplicação. Não substitua o banco do
servidor pelo banco local.

A migração `0008_contrato_salario_mensal` copia o salário cadastrado em cada
funcionário para seus contratos existentes e registra essa origem nas
observações. Isso fornece um valor inicial, não reconstrói salários históricos
que o sistema anterior não guardava por contrato. Nenhuma folha existente é
recalculada pela migração.

Validação: `python manage.py test folha funcionarios core --noinput`.

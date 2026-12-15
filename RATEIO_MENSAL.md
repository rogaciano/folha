# Rateio mensal com regras salvas

No menu **Folha & Pagamentos → Rateios mensais**, crie um plano e salve:

- Suporte Sênior e SuportePleno, juntos, dividem 40% do valor base.
- Os funcionários da função Gerente dividem 20% do valor base.
- Os 40% restantes ficam sem distribuir.

O formulário já sugere esses grupos quando encontra as funções cadastradas.
É possível alterar percentuais, escolher outras funções, limitar setores e
incluir funcionários em férias ou licença. Por padrão, a situação é Ativo.
Só participam funcionários vinculados à folha, com contrato na competência
e com Participa da Folha marcado. Função, setor e situação são os do cadastro
no momento da prévia. Não há rateio proporcional ao salário ou aos dias de
contrato: a divisão dentro de cada grupo é igual.

## Aplicação mensal

1. Gere a folha da competência e mantenha-a em rascunho.
2. No plano salvo, clique em **Aplicar no mês** e informe o valor base.
3. Confira os participantes e valores na prévia.
4. Confirme para criar os lançamentos em um evento próprio da folha.

O valor de cada grupo é truncado aos centavos para não exceder o percentual.
Centavos restantes na divisão entre pessoas são distribuídos por ordem
alfabética, com desempate pelo identificador do cadastro. O saldo não
distribuído inclui frações que não completaram um centavo.

Grupos sem participantes, funções repetidas entre grupos e soma superior a
100% impedem a aplicação. A confirmação exige uma prévia válida de até 30
minutos; se os participantes, regras ou valores mudarem, é preciso conferi-la
novamente. A mesma regra salva só pode ser aplicada uma vez por competência.

Cada aplicação registra regras, pessoas, valores e usuário. Alterar as regras
depois não altera o histórico. Excluir um evento ou lançamento pela folha
preserva o histórico, que sinaliza a remoção; isso não libera a reaplicação do
mesmo plano naquele mês.

## Atualização

Após backup do banco do servidor, na pasta do projeto:

```bash
source venv/bin/activate
git pull --ff-only origin main
python manage.py migrate --settings=config.settings.production
```

Reinicie o serviço da aplicação. A migração cria as tabelas de rateio; não cria
aplicações nem altera lançamentos de folhas existentes. Não copie o banco local
para o servidor.

Testes: `python manage.py test rateios folha funcionarios core --noinput`.

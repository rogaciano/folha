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
2. No plano salvo, clique em **Aplicar no mês**, escolha um evento existente (como **Pagamento Final**) em rascunho e informe o valor base.
3. Confira os participantes e valores na prévia.
4. Confirme para somar os lançamentos ao evento escolhido, sem criar outra folha ou evento. A prévia identifica o destino; trocar o destino exige nova conferência.

Cada valor individual é calculado pelo percentual do grupo dividido pela
quantidade de participantes e depois arredondado para reais inteiros: de R$ 0,50
para cima, sobe; abaixo disso, desce. Exemplos: R$ 191,15 → R$ 191,00;
R$ 477,85 → R$ 478,00. Todos do mesmo grupo recebem o mesmo valor.

Os totais e o saldo sem distribuir usam a soma dos valores arredondados.
Se essa soma ultrapassar o valor base disponível, a aplicação é bloqueada para
revisão dos percentuais. Aplicações anteriores mantêm os valores originais.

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

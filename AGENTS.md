# Regras de desenvolvimento do MacroSIP

- Qualquer alteração relevante a funcionalidades, arquitetura, algoritmos, dados, dependências, compilação ou testes obriga a atualizar a documentação afetada na mesma tarefa. Manter o changelog e os resultados experimentais coerentes com a entrega.
- O código original usa GPL-3.0-only, com identificadores SPDX e herança da licença do workspace nas crates próprias. Conservar licenças de terceiros, registar versão e origem e manter o Cargo.lock da aplicação.
- Usar MicroSIP-src apenas para leitura funcional. Preservar os oito relatórios históricos em docs/analise-microsip-3.23.7. O build e os testes do produto devem funcionar sem estas pastas.
- Manter o domínio independente de UI e motor. Documentar propriedade, duração, segurança de memória, threads e erros em cada fronteira nativa. Usar APIs públicas da revisão fixada de PJPROJECT.
- Proteger credenciais, áudio e identificadores pessoais. Usar segredos efémeros em laboratório. Excluir segredos e tráfego bruto de logs, argumentos, relatórios e controlo de versões.
- Compilar, formatar e testar as alterações. Distinguir resultados de simulação, execução nativa e ensaio com hardware por plataforma. Registar o que falta testar e o procedimento de reprodução. Consultar docs/poc para a configuração e âmbito da prova atual.

# ScxttZarek Minecraft Tools

**v0.1.1-beta · 5 ferramentas para Minecraft Java Edition**

CLI local em Python 3.11+ sem dependências. Compatível com qualquer launcher que permita localizar as pastas da instância, incluindo XMCL. Nenhum mod é executado.

## Uso

| Ferramenta | Comando |
|---|---|
| Minecraft Backup | `py -3 tools.py backup "caminho/do/mundo" "backup.zip"` |
| Server Status | `py -3 tools.py status exemplo.com --port 25565` |
| Nether Calculator | `py -3 tools.py nether 800 -400 to-nether` |
| Resource Pack Validator | `py -3 tools.py pack resourcepack.zip` |
| Mod List Exporter | `py -3 tools.py mods "caminho/mods" > mods.json` |

No Linux/macOS, use `python3` no lugar de `py -3`.

- **Backup:** feche o Minecraft ou servidor antes de copiar para garantir consistência. Cria um ZIP novo fora do mundo, não sobrescreve backups e verifica o CRC. Não copia links simbólicos/junções (as entradas ignoradas aparecem em `skipped`); verifica mudanças detectáveis do conjunto de arquivos, tamanho e mtime, mas não é um snapshot de um mundo ativo. Requer sistema de arquivos compatível com hard links.
- **Status:** usa o protocolo de status TCP do Java. Não faz login, não envia comandos. Retorna duração da consulta de status, não latência de ping; `--timeout` limita a leitura do pacote, mas DNS pode demorar mais. Aceita host e porta diretos; sem resolução de registros SRV, Bedrock ou consulta de mods. Use `--protocol` se o servidor exigir outra versão.
- **Nether:** converte X e Z por 8; não prevê pontos de portais, o Y não é convertido.
- **Resource pack:** valida somente estrutura básica (pack.mcmeta, assets e nomes em ZIP), não verifica renderização, integridade de texturas ou compatibilidade em uma versão.
- **Mods:** procura metadados Fabric, Forge, NeoForge e Quilt no primeiro nível da pasta. Alguns arquivos podem conter versões substituíveis em tempo de compilação ou metadados ausentes; reporta desconhecidos e erros. O JSON é impresso em stdout.

## Testes

```sh
python -m unittest -v
```

25 testes passaram localmente em Linux, incluindo backup CRC e comparação binária de 1 MiB, alterações durante o backup, links ignorados, ZIP malformado/criptografado, dados Fabric/Forge/NeoForge/Quilt, pacotes de status inválidos e timeout. Ainda não verificado em servidores públicos, Bedrock, instâncias Windows reais ou todos os formatos/versionamentos de mods. Não é um mod nem um launcher.

# Så fungerar pipelinen

Det här dokumentet förklarar hur Trader Ninos testas och levereras automatiskt, och varför
varje del finns.

## Flödet

```
  ändring på en gren
        │
        ▼
  pre-commit (lokalt) ── ruff stoppar uppenbara fel innan commit
        │
        ▼
  pull request ─────────► CI: lint ─┐
                          CI: tester (3.12, 3.15) ─┤
                                    └─► Docker build + röktest
        │  alla gröna (branch protection kräver det)
        ▼
  merge till main
        │
        ▼
  git tag v0.2.0 ───────► Release: tester → image till ghcr.io → GitHub-release
                                                  │
                                                  ▼
                                   driftsättning på Render → väntar på rätt version
```

## Delarna

**Continuous Integration (CI)** betyder att varje ändring integreras i huvudgrenen ofta och
kontrolleras automatiskt. Här görs tre kontroller:

| Jobb | Vad det gör | Varför |
|---|---|---|
| Lint | `ruff check` mot reglerna i `pyproject.toml` | Fångar oanvända variabler, odefinierade namn och vanliga buggmönster innan de körs |
| Tester | `pytest` på lägsta (3.12) och senaste (3.15) Python, med täckningsgrad | README lovar 3.12+, och Docker-imagen ska gå över till den senaste, så båda måste provas. Ett test kontrollerar att ingen strategi kan se in i framtiden |
| Docker | Bygger imagen, startar den och anropar `/api/health` | Att koden fungerar på min dator räcker inte. Imagen är det som faktiskt levereras |

Docker-jobbet körs bara om de två första är gröna (`needs:`), så att ingen tid läggs på att bygga
något som redan är trasigt. `concurrency` avbryter gamla körningar när en ny push kommer.

**Continuous Delivery (CD)** betyder att det som klarar pipelinen alltid går att leverera. En
versionstagg som `v0.2.0` startar `release.yml`, som:

1. kör lint och tester igen,
2. bygger imagen och taggar den `0.2.0`, `0.2` och `latest` (semantisk versionering),
3. publicerar den till GitHub Container Registry med det inbyggda `GITHUB_TOKEN` (inga lösenord i koden),
4. skapar en release på GitHub med automatiska release notes.

**Driftsättning (deploy)** sker i sista jobbet i `release.yml`. Render kör samma image som
publicerades till ghcr.io. Jobbet anropar Renders *deploy hook* med den nya versionens tagg och
frågar sedan `/api/health` var 15:e sekund tills demon svarar med det nya versionsnumret. Svarar
den inte inom tio minuter blir jobbet rött. Att släppa en version betyder alltså att den faktiskt
körs ute på nätet, inte bara att en fil har byggts.

Två saker måste stämma för att det ska fungera:
- Taggen och `__version__` i `trader_ninos/__init__.py` måste vara samma. Release-flödet stoppar
  direkt om de skiljer sig, annars skulle kontrollen efter driftsättningen aldrig bli grön.
- Hemligheten `RENDER_DEPLOY_HOOK_URL` och variabeln `APP_URL` måste finnas under
  *Settings → Secrets and variables → Actions*. Deploy hooken är en hemlighet, eftersom vem som
  helst som har den kan starta en driftsättning.

**Publikt läge.** På Render körs appen med `TN_PUBLIC=1`. Då går det inte att läsa egna CSV-filer
från servern, källor och id:n kontrolleras mot en vitlista innan något läses, de tyngsta
inställningarna begränsas och minnet rensar gamla rapporter och demokonton. Allt som är öppet mot
nätet ska utgå från att någon skickar konstig indata.

**Branch protection** på `main` gör att ingen, inte heller jag, kan pusha direkt. Allt går via
pull request och CI måste vara grön. Det ställs in under *Settings → Branches* på GitHub.

**Dependabot** letar varje vecka efter nya versioner av Python-paket, GitHub Actions och
Docker-basimagen och öppnar en pull request. CI avgör om uppdateringen är säker att ta in.

**HEALTHCHECK** i Dockerfilen gör att Docker själv kan se om appen svarar, inte bara om
processen lever. Samma idé används av Kubernetes och molntjänster för att starta om trasiga
containrar.

## Vanliga kommandon

```bash
ruff check .                     # samma kodgranskning som i CI
pytest --cov=trader_ninos        # tester med täckningsgrad
docker build -t trader-ninos .   # samma image som i CI
pre-commit install               # kör ruff automatiskt före varje commit

git tag v0.2.0 && git push origin v0.2.0   # släpp en ny version (ändra __version__ först)
```

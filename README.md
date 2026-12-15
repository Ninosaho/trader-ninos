# Trader Ninos

[![CI](https://github.com/Ninosaho/trader-ninos/actions/workflows/ci.yml/badge.svg)](https://github.com/Ninosaho/trader-ninos/actions/workflows/ci.yml)

**Prova demon:** [trader-ninos.onrender.com](https://trader-ninos.onrender.com) (första besöket kan ta en minut medan servern vaknar)

Det är lätt att hitta en handelsstrategi som hade gjort en rik i efterhand. Prova tillräckligt
många inställningar på gammal börsdata, så dyker det alltid upp något som ser fantastiskt ut.
Frågan är om det någonsin fungerade på riktigt, eller om man bara hittade mönster i brus.

Jag byggde Trader Ninos för att kunna svara på den frågan. Plattformen testar ett antal kända
strategier på upp till 34 års börsdata och försöker aktivt bevisa att varje bra resultat bara är
tur. Det som överlever är värt att titta närmare på. Det som inte överlever går att lägga ner direkt.

*Ninos Aho, data- och systemvetenskap vid Stockholms universitet.
Byggt genom vibe coding med Claude, som en del av att lära mig utveckla större projekt med AI.*

![Strategilabbet efter en testkörning](docs/dashboard.png)
<sub>Strategilabbet efter en testkörning på syntetisk data med en inbyggd trend, där plattformen ska
hitta något. Resultaten från riktig börsdata finns nedan.</sub>

## Vad jag kom fram till

Jag körde 73 strategivarianter på tre index, alltså 219 försök totalt:

| Index | Period | Godkända |
|---|---|---|
| S&P 500 (SPY) | 1993–2026, 33,8 år | 0 av 73 |
| Nasdaq 100 (QQQ) | 1999–2026, 27,7 år | 0 av 73 |
| OMXS30 | 2008–2026, 18,0 år | 0 av 73 |

**Ingen av de 219 varianterna klarade kraven.** Flera såg bra ut på den data de valdes på,
men föll när de prövades på ny data, efter kostnader och mot slumpen.

Det låter kanske som ett misslyckande, men det är precis det man förväntar sig av enkla
strategier på stora, effektiva index. För att vara säker på att plattformen inte bara säger nej
till allt testade jag den även på konstruerad data med ett verkligt mönster. Där godkände den
trendstrategierna och underkände resten, som den ska.

## Hur den avgör om något är tur

Varje variant måste klara fem saker:

1. **Fungera på data den aldrig har sett.** Inställningarna väljs på de första 70 % av historiken
   och prövas sedan på de sista 30 %. Kravet är en Sharpekvot på minst 0,5.
2. **Vara bättre än den bästa av många slumpförsök.** Testar man 73 varianter kommer någon att se
   bra ut av ren tur. Deflated Sharpe Ratio (Bailey och López de Prado, 2014) räknar ut hur bra
   och kräver att resultatet ligger tydligt över det.
3. **Ha gjort minst 30 affärer.** Några få lyckade affärer säger ingenting.
4. **Slå blandade marknader.** Jag blandar om dagarna i testperioden 500 gånger. Börsen stiger
   lika mycket men utan mönster. En strategi som bara åker med börsen klarar sig lika bra där och
   faller på det här kravet.
5. **Hålla i bootstrap-simuleringar.** Testperioden spelas om tusentals gånger i nya kombinationer.
   Om resultatet hänger på ett par lyckliga år syns det här.

Allt räknas efter courtage och slippage (0,16 % tur och retur som standard). Varje
strategifamilj körs dessutom med walk-forward, där inställningarna väljs om varje år med
bara den data som fanns då.

## Strategierna

Glidande medelvärden, tidsseriemomentum, trendfilter, RSI, Bollinger-band, Donchian-utbrott och
månadsskifteseffekten. Varje strategi testas med flera inställningar, totalt 73 varianter. Alla
köper eller står utanför; ingen blankar eller lånar.

## Köra den själv

Du behöver Python 3.12 eller senare.

```bash
git clone https://github.com/Ninosaho/trader-ninos
cd trader-ninos
python -m venv .venv
.venv\Scripts\activate           # Mac/Linux: source .venv/bin/activate
pip install -r requirements-dev.txt
```

Testa strategierna på ett eller flera index:

```bash
python -m trader_ninos research --source "SPY,QQQ,^OMX" --start 1993-01-01
```

Eller starta dashboarden och öppna http://127.0.0.1:8000:

```bash
python -m trader_ninos serve
```

Dashboarden är byggd kring en aktie i taget. Man söker på namn eller ticker (t.ex. "Nvidia",
"Volvo" eller `ERIC-B.ST`) och får en kursgraf med glidande medelvärden, nyckeltal som P/E,
börsvärde och direktavkastning, och kan jämföra med upp till fem andra aktier i samma graf.
Därifrån kan man testa alla strategier på just den aktien och demohandla: välja en strategi och
ett startdatum och spela upp historiken dag för dag, med låtsaspengar och riktiga kostnader.

Under **Mina aktier** lägger man in de aktier man äger eller bevakar, med antal och inköpspris, och
ser värde, resultat och de senaste nyheterna om dem samlat. Listan sparas bara i den egna
webbläsaren. När Yahoo inte lämnar ut färdiga nyckeltal räknar plattformen fram P/E, börsvärde,
direktavkastning, beta och marginaler själv ur kvartalsrapporter, utdelningar och kurser.

Utan internet går det att köra på syntetisk data med `--source synthetic` (inget mönster) eller
`--source synthetic:trend` (inbyggt mönster). Med Docker räcker det med `docker compose up --build`.

`pytest` kör testerna. Ett av dem kontrollerar att ingen strategi kan se in i framtiden: alla
positioner räknas om på avklippt data och måste bli exakt desamma.

## Hur koden hänger ihop

| Fil | Innehåll |
|---|---|
| `data.py` | Hämtar kurser från Yahoo Finance, läser CSV eller skapar syntetisk data |
| `market.py` | Aktiesök, nyheter och nyckeltal från Yahoo Finance, med egna uträkningar och reservvägar |
| `strategies.py` | Strategierna och deras inställningar |
| `backtest.py` | Räknar ut avkastning dag för dag, med kostnader |
| `metrics.py` | Sharpekvot, nedgång, Deflated Sharpe och bootstrap |
| `research.py` | Kör allt, tillämpar de fem kraven och skriver rapporten |
| `paper.py` | Demohandeln |
| `api.py` | Webbservern (FastAPI) |
| `static/index.html` | Dashboarden: sök, kursgraf, nyckeltal, nyheter, Mina aktier, strategilabb och demohandel |

## Tester och leverans (CI/CD)

Varje ändring går genom en pipeline i GitHub Actions innan den hamnar på `main`:

- **CI** (`.github/workflows/ci.yml`): kodgranskning med ruff, alla tester på Python 3.12 och 3.15
  med täckningsgrad, och ett röktest där Docker-imagen byggs, startas och måste svara på `/api/health`.
- **CD** (`.github/workflows/release.yml`): när jag taggar en version (`git tag v0.2.0 && git push --tags`)
  körs testerna igen, imagen publiceras till `ghcr.io/ninosaho/trader-ninos`, en release skapas och
  den nya versionen driftsätts automatiskt på Render. Pipelinen väntar tills den publika demon svarar
  med rätt versionsnummer.
- **Dependabot** föreslår uppdateringar av beroenden, och varje förslag går genom samma pipeline.
- **pre-commit** kör ruff lokalt innan varje commit (`pip install pre-commit && pre-commit install`).

Den färdiga imagen går att köra direkt: `docker run -p 8000:8000 ghcr.io/ninosaho/trader-ninos:latest`.
Mer om hur pipelinen är uppbyggd finns i [docs/ci-cd.md](docs/ci-cd.md).

## Det här gör den inte

Den handlar ett instrument i taget och bara åt ett håll. Sharpekvoten räknas utan riskfri ränta.
Permutationstestet tar bort perioder av hög och låg volatilitet, vilket kan missgynna strategier
som bygger på just det. Demohandeln spelar upp historik och är inte kopplad till någon mäklare.

Inget här är investeringsrådgivning.

## Vad jag vill bygga vidare på

- En strategi baserad på maskininlärning, prövad mot samma fem krav
- Fler marknader, som svenska aktier, råvaror och krypto


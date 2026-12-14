# Trader Ninos

En plattform för kvantitativ strategiforskning i Python. Den testar handelsstrategier
på årtionden av börsdata och avgör om ett bra resultat håller eller bara är tur.

De flesta strategier som ser lysande ut i en backtest har egentligen bara anpassats
till historiken (överanpassning). Trader Ninos är byggd för att avslöja det.

## Vad plattformen gör

1. **Hämtar data**: justerade dagskurser från Yahoo Finance, en egen CSV-fil eller
   syntetisk testdata.
2. **Testar 73 strategivarianter** i sju familjer: glidande medelvärden, momentum,
   trendfilter, RSI, Bollinger, Donchian-utbrott och månadsskifteseffekten.
3. **Räknar med realistiska kostnader**: courtage och slippage dras vid varje affär
   (standard 3 + 5 baspunkter per sida, alltså 0,16 % tur och retur).
4. **Delar upp datan**: de första 70 % används för att välja inställningar, de sista
   30 % (testdata) har strategin aldrig sett.
5. **Prövar varje variant mot fem krav** (se nedan). Bara de som klarar alla blir godkända.
6. **Kör walk-forward**: inställningarna väljs om varje år med enbart historisk data,
   så att man ser hur det hade gått i verkligheten.
7. **Visar allt i en webbdashboard** med en simulerad demohandel där man spelar upp
   historiken dag för dag.

## De fem kraven

| # | Krav | Vad det skyddar mot |
|---|---|---|
| 1 | Sharpe ≥ 0,5 på testdata | Strategier som bara fungerade i den data de valdes på |
| 2 | Deflated Sharpe ≥ 0,95 | Att den bästa av många försök ser bra ut av ren tur |
| 3 | Minst 30 affärer | Slutsatser dragna från ett fåtal affärer |
| 4 | Permutationstest, p < 0,05 | Strategier som bara tjänar på att börsen stiger |
| 5 | Bootstrap: 5:e percentilen av Sharpe > 0 | Resultat som beror på några få lyckliga perioder |

Krav 4 och 5 är Monte Carlo-simuleringar och körs bara på varianter som klarat 1–3.

**Permutationstestet** blandar om ordningen på dagarnas avkastning i testperioden.
Börsens genomsnittliga uppgång finns kvar men alla tidsmönster försvinner. Om strategin
inte gör det bättre än på de blandade marknaderna har den ingen verklig timing.

**Deflated Sharpe Ratio** (Bailey & López de Prado, 2014) räknar ut vilken Sharpekvot
den bästa av N strategier utan fördel skulle få av ren tur, och kräver att resultatet
ligger tydligt över det. Standardinställningen använder variansen för en strategi utan
fördel (`dsr_variance="null"`). Alternativet `"empirical"` använder spridningen mellan
de testade varianterna, som i originalartikeln. Det blir dock missvisande när vissa
familjer har en verklig fördel och andra en verklig nackdel.

## Kom igång

Kräver Python 3.10 eller senare.

```bash
python -m venv .venv
source .venv/bin/activate        # Windows: .venv\Scripts\activate
pip install -r requirements-dev.txt
pytest                           # kör testerna
```

### Kör forskning från kommandoraden

```bash
# Ett index
python -m trader_ninos research --source SPY --start 1993-01-01

# Flera index på en gång, med sammanställning
python -m trader_ninos research --source SPY,QQQ,^OMX --start 1993-01-01

# Utan internet: syntetisk data
python -m trader_ninos research --source synthetic
python -m trader_ninos research --source synthetic:trend
```

Rapporter sparas som JSON och Markdown i mappen `reports/`.

### Starta dashboarden

```bash
python -m trader_ninos serve
```

Öppna http://127.0.0.1:8000. API-dokumentationen finns på http://127.0.0.1:8000/docs.

### Med Docker

```bash
docker compose up --build
```

## Två inbyggda kontroller

Plattformen är bara användbar om den både avvisar brus och hittar verkliga mönster.
Därför testas båda sakerna i `tests/test_core.py`:

- **`synthetic`**: kurser utan något förutsägbart mönster. Ingen variant får godkännas.
- **`synthetic:trend`**: kurser med en dold trend. Trendstrategierna ska godkännas
  medan återgångsstrategierna ska underkännas.

Testerna kontrollerar dessutom att ingen strategi tittar in i framtiden. Positionerna
räknas om på avklippt data och måste bli exakt desamma som på hela serien.

## Projektstruktur

```
trader_ninos/
  data.py        datakällor (Yahoo Finance, CSV, syntetisk)
  strategies.py  strategier och parametergrid
  backtest.py    backtestmotor med kostnader
  metrics.py     Sharpe, nedgång, PSR, Deflated Sharpe, bootstrap
  research.py    hela forskningsflödet, krav, walk-forward, rapport
  paper.py       simulerad demohandel
  api.py         FastAPI-endpoints
  static/        dashboard (HTML + JavaScript, inga externa beroenden)
tests/           pytest
```

## API

| Metod | Sökväg | Beskrivning |
|---|---|---|
| GET | `/api/strategies` | Alla strategier och varianter |
| POST | `/api/research` | Kör forskning, t.ex. `{"source": "SPY"}` |
| GET | `/api/research/{id}` | Hämta en sparad rapport |
| POST | `/api/paper` | Starta demokonto |
| POST | `/api/paper/{id}/step` | Spela fram `{"days": 21}` handelsdagar |
| GET | `/api/paper/{id}` | Demokontots läge |

## Begränsningar

- Endast köp-positioner (ingen blankning, ingen hävstång) och ett instrument åt gången.
- Sharpekvoten räknas utan riskfri ränta, både för strategier och köp-och-behåll.
- Permutationstestet tar bort volatilitetskluster, vilket kan påverka strategier som
  bygger på volatilitet.
- Varianterna är starkt korrelerade. Det effektiva antalet oberoende försök är därför
  lägre än 73, vilket gör Deflated Sharpe något strängare än nödvändigt.
- Demohandeln spelar upp historisk data. Den är inte kopplad till någon mäklare.
- Inget här är investeringsrådgivning.

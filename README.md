# oran-takip

Futbolda 1/2 ve 2/1 (İY/MS) oranlarını izleyen, para yatırmayan test sistemi.

- **Sonuçlar:** [RAPOR.md](RAPOR.md)
- `oran.py topla`: her gece biten maçların oran geçmişini toplar.
- `oran.py canli`: günde 3 kez yaklaşan maçlara bakar ve eşikleri hesaplar.
- Oranlar OddsPapi'den, maç sonuçları football-data.co.uk'den gelir. iddaa oranı içermez.
- API anahtarı yalnızca `ODDSPAPI_KEY` adlı depo gizli anahtarında durur.
- Deneme: `python testler/test_sahte.py`

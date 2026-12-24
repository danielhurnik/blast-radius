# Měsíční účetní závěrka

Postup pro první pracovní den v měsíci. Uzavírá se vždy předchozí měsíc. V celém postupu je příkladem
březen 2025.

1. **Bankovní výpisy.** V části Párování plateb musí být nahrané výpisy za všechny dny měsíce a ze všech
   bank. Chybějící soubor nahrajte.
2. **Nedořešené řádky.** Projděte řádky ve stavu Navrženo, Nesouhlasí a Nespárováno. Každý buď spárujte
   s výplatou, nebo ignorujte. Bankovní poplatky a příchozí platby se ignorují vždy.
3. **Výplaty.** Žádná výplata z minulého měsíce by neměla zůstat ve stavu Odeslána. Pokud ji banka
   vrátila, označte ji jako nezdařenou a uveďte důvod.
4. **Blokace.** U prodejců s blokovanou částkou ověřte, že důvod stále platí. Ostatní blokace uvolněte.
5. **Vklady a opravy.** Ruční zápisy musí mít datum v uzavíraném měsíci a srozumitelnou poznámku. Chybný
   zápis stornujte v Deníku a zaúčtujte znovu.
6. **Kurzy.** V části Poplatky a kurzy zkontrolujte kurz k poslednímu dni měsíce. Přepočítává se jím
   konečný zůstatek účtů, které nejsou v eurech.
7. **Uzavření výpisů.** Úloha `close-statements` běží prvního dne v měsíci ve 2:30 UTC. Uzavřený měsíc
   poznáte podle toho, že u výpisu není upozornění na neuzavřený měsíc. Když neproběhla, spusťte ji ručně
   na serveru ve složce `server/`:

   ```sh
   python3 -m larkspur.cli --env production run-job close-statements --day 2025-04-01
   ```

8. **Kontrola.** U tří prodejců porovnejte konečný zůstatek za březen s počátečním zůstatkem za duben.
9. **Stažení.** Výpisy stáhněte jako CSV a uložte do složky měsíce. Oddělovačem je středník, částky
   mají desetinnou čárku a soubor je v UTF-8, při otevírání v tabulkovém programu to nastavte ručně.

## Opravy po uzavření

Výpis se vždy počítá znovu ze zápisů, uložené součty se už nemění. Do uzavřeného měsíce proto nic
nedoplňujte. Opravu zaúčtujte s dnešním datem a do poznámky napište, čeho se týká.

## Na koho se obrátit

Závěrku má na starosti Tomáš Vlnovský (`tomas@example.com`). Se spuštěním úlohy na serveru pomůže
Oluwaseun Brackley (`seun@example.com`).

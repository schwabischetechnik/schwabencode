<?php
// Fachlogik: Warenkorb mit Positionen, Rabatt und Mehrwertsteuer.
declare(strict_types=1);

const MWST_SAETZE = [7, 19];
const HOECHSTRABATT_PROZENT = 50;
const HOECHSTMENGE = 99;

final class Warenkorb
{
    /** @var array<int, array{artikel_id:int, name:string, menge:int, einzelpreis_cent:int, mwst_satz:int}> */
    private array $positionen = [];
    private int $rabatt_prozent = 0;

    public function hinzufuegen(array $artikel, int $menge = 1): void
    {
        if ($menge < 1) {
            throw new InvalidArgumentException('Menge muss mindestens 1 sein');
        }
        if (!in_array((int) $artikel['mwst_satz'], MWST_SAETZE, true)) {
            throw new InvalidArgumentException('Unbekannter Mehrwertsteuersatz');
        }
        $id = (int) $artikel['id'];
        $bisher = $this->positionen[$id]['menge'] ?? 0;
        if ($bisher + $menge > HOECHSTMENGE) {
            throw new InvalidArgumentException('Höchstmenge je Artikel überschritten');
        }
        $this->positionen[$id] = [
            'artikel_id' => $id,
            'name' => (string) $artikel['name'],
            'menge' => $bisher + $menge,
            'einzelpreis_cent' => (int) $artikel['preis_cent'],
            'mwst_satz' => (int) $artikel['mwst_satz'],
        ];
    }

    public function entfernen(int $artikel_id, int $menge = 1): void
    {
        if (!isset($this->positionen[$artikel_id])) {
            return;
        }
        $rest = $this->positionen[$artikel_id]['menge'] - $menge;
        if ($rest <= 0) {
            unset($this->positionen[$artikel_id]);
        } else {
            $this->positionen[$artikel_id]['menge'] = $rest;
        }
    }

    public function rabatt_setzen(int $prozent): void
    {
        if ($prozent < 0 || $prozent > HOECHSTRABATT_PROZENT) {
            throw new InvalidArgumentException('Rabatt außerhalb des erlaubten Bereichs');
        }
        $this->rabatt_prozent = $prozent;
    }

    public function positionen(): array
    {
        return array_values($this->positionen);
    }

    public function ist_leer(): bool
    {
        return $this->positionen === [];
    }

    public function zwischensumme_cent(): int
    {
        $summe = 0;
        foreach ($this->positionen as $p) {
            $summe += $p['menge'] * $p['einzelpreis_cent'];
        }
        return $summe;
    }

    public function rabatt_cent(): int
    {
        return intdiv($this->zwischensumme_cent() * $this->rabatt_prozent, 100);
    }

    public function summe_cent(): int
    {
        return $this->zwischensumme_cent() - $this->rabatt_cent();
    }

    /** Enthaltene Mehrwertsteuer je Satz in Cent, kaufmännisch gerundet, nach Rabatt. */
    public function mwst_je_satz(): array
    {
        $brutto = [];
        foreach ($this->positionen as $p) {
            $satz = $p['mwst_satz'];
            $brutto[$satz] = ($brutto[$satz] ?? 0) + $p['menge'] * $p['einzelpreis_cent'];
        }
        $ergebnis = [];
        foreach ($brutto as $satz => $betrag) {
            $nach_rabatt = $betrag * (100 - $this->rabatt_prozent) / 100;
            $ergebnis[$satz] = (int) round($nach_rabatt * $satz / (100 + $satz));
        }
        ksort($ergebnis);
        return $ergebnis;
    }
}

function euro(int $cent): string
{
    $vorzeichen = $cent < 0 ? '-' : '';
    $cent = abs($cent);
    return sprintf('%s%d,%02d €', $vorzeichen, intdiv($cent, 100), $cent % 100);
}

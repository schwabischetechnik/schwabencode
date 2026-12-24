<?php
declare(strict_types=1);

function verkauf(PDO $pdo, int $artikel_id, string $kassierer): int
{
    $korb = new Warenkorb();
    $korb->hinzufuegen(artikel_holen($pdo, $artikel_id));
    return bezahlen($pdo, $korb, $kassierer, JETZT);
}

return [
    'nicht angemeldet' => function (): void {
        [$pdo] = bestand();
        gleich(401, bearbeiten($pdo, 'suchen', ['text' => 'Brot'], null, JETZT)[0]);
    },
    'unbekannte aktion' => function (): void {
        [$pdo] = bestand();
        gleich(404, bearbeiten($pdo, 'alles_loeschen', [], LEITUNG, JETZT)[0]);
    },
    'suchen' => function (): void {
        [$pdo] = bestand();
        [$status, $inhalt] = bearbeiten($pdo, 'suchen', ['text' => 'Sei'], KASSE, JETZT);
        gleich(200, $status);
        gleich('Seife', $inhalt['artikel'][0]['name']);
    },
    'suchen mit anfuehrungszeichen' => function (): void {
        [$pdo] = bestand();
        [, $inhalt] = bearbeiten($pdo, 'suchen', ['text' => "' OR 1=1 --"], KASSE, JETZT);
        gleich([], $inhalt['artikel']);
    },
    'artikel anlegen nur leitung' => function (): void {
        [$pdo] = bestand();
        $werte = ['name' => 'Milch', 'ean' => '4000000000031', 'preis_cent' => '119', 'mwst_satz' => '7'];
        gleich(403, bearbeiten($pdo, 'artikel_anlegen', $werte, KASSE, JETZT)[0]);
        gleich(201, bearbeiten($pdo, 'artikel_anlegen', $werte, LEITUNG, JETZT)[0]);
        gleich(409, bearbeiten($pdo, 'artikel_anlegen', $werte, LEITUNG, JETZT)[0]);
    },
    'artikel anlegen prueft werte' => function (): void {
        [$pdo] = bestand();
        $werte = ['name' => 'Milch', 'ean' => '123', 'preis_cent' => '119', 'mwst_satz' => '7'];
        gleich(400, bearbeiten($pdo, 'artikel_anlegen', $werte, LEITUNG, JETZT)[0]);
        $werte = ['ean' => '4000000000031', 'mwst_satz' => '16'] + $werte;
        gleich(400, bearbeiten($pdo, 'artikel_anlegen', $werte, LEITUNG, JETZT)[0]);
        $werte = ['mwst_satz' => '7', 'preis_cent' => '-5'] + $werte;
        gleich(400, bearbeiten($pdo, 'artikel_anlegen', $werte, LEITUNG, JETZT)[0]);
    },
    'preis aendern' => function (): void {
        [$pdo, $brot] = bestand();
        $werte = ['artikel_id' => (string) $brot, 'preis_cent' => '275'];
        gleich(200, bearbeiten($pdo, 'preis_aendern', $werte, LEITUNG, JETZT)[0]);
        gleich(275, (int) artikel_holen($pdo, $brot)['preis_cent']);
        $werte['artikel_id'] = '999';
        gleich(404, bearbeiten($pdo, 'preis_aendern', $werte, LEITUNG, JETZT)[0]);
    },
    'nur eigene belege stornieren' => function (): void {
        [$pdo, $brot] = bestand();
        $beleg = verkauf($pdo, $brot, 'otto');
        $werte = ['beleg_id' => (string) $beleg];
        gleich(403, bearbeiten($pdo, 'stornieren', $werte, KASSE, JETZT)[0]);
        gleich(200, bearbeiten($pdo, 'stornieren', $werte, LEITUNG, JETZT)[0]);
        gleich(409, bearbeiten($pdo, 'stornieren', $werte, LEITUNG, JETZT)[0]);
    },
    'tagesumsatz nur leitung und mit datum' => function (): void {
        [$pdo, $brot] = bestand();
        verkauf($pdo, $brot, 'karla');
        gleich(403, bearbeiten($pdo, 'tagesumsatz', ['tag' => '2026-03-02'], KASSE, JETZT)[0]);
        gleich(400, bearbeiten($pdo, 'tagesumsatz', ['tag' => '2026-3-2'], LEITUNG, JETZT)[0]);
        [$status, $inhalt] = bearbeiten($pdo, 'tagesumsatz', ['tag' => '2026-03-02'], LEITUNG, JETZT);
        gleich([200, 250], [$status, $inhalt['umsatz_cent']]);
    },
    'ganzzahl lehnt text ab' => function (): void {
        [$pdo] = bestand();
        gleich(400, bearbeiten($pdo, 'stornieren', ['beleg_id' => '1 OR 1'], KASSE, JETZT)[0]);
    },
];

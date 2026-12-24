<?php
declare(strict_types=1);

return [
    'grund des scheiterns bleibt erhalten' => function (): void {
        [$pdo, , $seife] = bestand();
        $korb = new Warenkorb();
        $korb->hinzufuegen(artikel_holen($pdo, $seife), 4);
        $meldung = '';
        try {
            bezahlen($pdo, $korb, 'karla', JETZT);
        } catch (KassenFehler $fehler) {
            $meldung = $fehler->getMessage();
        }
        gleich(true, str_contains($meldung, 'Bestand reicht nicht'));
    },
];

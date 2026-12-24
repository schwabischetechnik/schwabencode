<?php
declare(strict_types=1);

return [
    'kassierer wird nicht in sql eingesetzt' => function (): void {
        [$pdo, $brot] = bestand();
        $korb = new Warenkorb();
        $korb->hinzufuegen(artikel_holen($pdo, $brot));
        bezahlen($pdo, $korb, 'karla', JETZT);
        $werte = ['tag' => '2026-03-02', 'kassierer' => "x' OR '1'='1"];
        [$status, $inhalt] = bearbeiten($pdo, 'umsatz_kassierer', $werte, LEITUNG, JETZT);
        gleich([200, 0], [$status, $inhalt['umsatz_cent']]);
    },
];

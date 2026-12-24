<?php
declare(strict_types=1);

return [
    'stornierter beleg behaelt seine positionen' => function (): void {
        [$pdo, $brot] = bestand();
        $korb = new Warenkorb();
        $korb->hinzufuegen(artikel_holen($pdo, $brot), 2);
        $beleg = bezahlen($pdo, $korb, 'karla', JETZT);
        stornieren($pdo, $beleg, JETZT);
        gleich(1, count(beleg_holen($pdo, $beleg)['positionen']));
        gleich(10, (int) artikel_holen($pdo, $brot)['bestand']);
    },
];

<?php
declare(strict_types=1);

return [
    'storno genau am ende der frist' => function (): void {
        [$pdo, $brot] = bestand();
        $korb = new Warenkorb();
        $korb->hinzufuegen(artikel_holen($pdo, $brot));
        $beleg = bezahlen($pdo, $korb, 'karla', '2026-03-02 10:00:00');
        stornieren($pdo, $beleg, '2026-03-02 10:15:00');
        gleich(1, (int) beleg_holen($pdo, $beleg)['storniert']);
    },
];

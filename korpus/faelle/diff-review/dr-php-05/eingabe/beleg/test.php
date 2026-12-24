<?php
declare(strict_types=1);

return [
    'stornofrist gilt auch nachtraeglich' => function (): void {
        [$pdo, $brot] = bestand();
        $korb = new Warenkorb();
        $korb->hinzufuegen(artikel_holen($pdo, $brot));
        $id = bezahlen($pdo, $korb, 'karla', JETZT);
        $werte = ['beleg_id' => (string) $id, 'nachtraeglich' => '1'];
        gleich(409, bearbeiten($pdo, 'stornieren', $werte, KASSE, '2026-03-02 11:00:00')[0]);
    },
];

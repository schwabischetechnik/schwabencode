<?php
declare(strict_types=1);

return [
    'kasse storniert keine fremden belege' => function (): void {
        [$pdo, $brot] = bestand();
        $korb = new Warenkorb();
        $korb->hinzufuegen(artikel_holen($pdo, $brot));
        $id = bezahlen($pdo, $korb, 'kurt', JETZT);
        gleich(403, bearbeiten($pdo, 'stornieren', ['beleg_id' => (string) $id], KASSE, JETZT)[0]);
        gleich(0, (int) beleg_holen($pdo, $id)['storniert']);
    },
];

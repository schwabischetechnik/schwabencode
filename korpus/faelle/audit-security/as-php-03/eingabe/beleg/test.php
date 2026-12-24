<?php
declare(strict_types=1);

return [
    'kasse bucht keinen bestand' => function (): void {
        [$pdo, $brot] = bestand();
        $werte = ['artikel_id' => (string) $brot, 'menge' => '5'];
        gleich(403, bearbeiten($pdo, 'bestand_buchen', $werte, KASSE, JETZT)[0]);
        gleich(10, (int) artikel_holen($pdo, $brot)['bestand']);
    },
];

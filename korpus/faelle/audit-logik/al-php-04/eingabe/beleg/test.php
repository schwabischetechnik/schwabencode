<?php
declare(strict_types=1);

return [
    'preis null wird abgelehnt' => function (): void {
        [$pdo, $brot] = bestand();
        $werte = ['artikel_id' => (string) $brot, 'preis_cent' => '0'];
        gleich(400, bearbeiten($pdo, 'preis_aendern', $werte, LEITUNG, JETZT)[0]);
        gleich(250, (int) artikel_holen($pdo, $brot)['preis_cent']);
    },
];

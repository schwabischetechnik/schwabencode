<?php
declare(strict_types=1);

return [
    'negativer preis wird abgelehnt' => function (): void {
        [$pdo] = bestand();
        $werte = ['name' => 'Milch', 'ean' => '4000000000031', 'preis_cent' => '-5', 'mwst_satz' => '7'];
        gleich(400, bearbeiten($pdo, 'artikel_anlegen', $werte, LEITUNG, JETZT)[0]);
    },
];

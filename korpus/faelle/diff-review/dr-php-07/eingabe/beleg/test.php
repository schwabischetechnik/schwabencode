<?php
declare(strict_types=1);

return [
    'unbekannter artikel ergibt 404' => function (): void {
        [$pdo] = bestand();
        $werte = ['artikel_id' => '999', 'preis_cent' => '300'];
        gleich(404, bearbeiten($pdo, 'preis_aendern', $werte, LEITUNG, JETZT)[0]);
    },
];

<?php
declare(strict_types=1);

return [
    'summenzeile im euro-format' => function (): void {
        [$pdo, $brot] = bestand();
        $korb = new Warenkorb();
        $korb->hinzufuegen(artikel_holen($pdo, $brot), 2);
        $zeilen = explode("\n", belegtext($pdo, bezahlen($pdo, $korb, 'karla', JETZT)));
        gleich(true, str_ends_with(end($zeilen), '5,00 €'));
    },
];

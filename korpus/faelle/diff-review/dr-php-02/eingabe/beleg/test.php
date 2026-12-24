<?php
declare(strict_types=1);

return [
    'ganze menge entfernen leert den korb' => function (): void {
        $korb = new Warenkorb();
        $korb->hinzufuegen(['id' => 1, 'name' => 'Brot', 'preis_cent' => 250, 'mwst_satz' => 7], 2);
        $korb->entfernen(1, 2);
        gleich(true, $korb->ist_leer());
    },
];

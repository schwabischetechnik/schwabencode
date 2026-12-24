<?php
declare(strict_types=1);

return [
    'rabatt rechnet mit cent' => function (): void {
        $korb = new Warenkorb();
        $korb->hinzufuegen(['id' => 2, 'name' => 'Seife', 'preis_cent' => 199, 'mwst_satz' => 19]);
        $korb->rabatt_setzen(10);
        gleich(19, $korb->rabatt_cent());
    },
];

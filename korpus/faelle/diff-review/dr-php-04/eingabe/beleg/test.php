<?php
declare(strict_types=1);

return [
    'mwst wird kaufmaennisch gerundet' => function (): void {
        $korb = new Warenkorb();
        $korb->hinzufuegen(['id' => 1, 'name' => 'Brot', 'preis_cent' => 250, 'mwst_satz' => 7], 2);
        $korb->hinzufuegen(['id' => 2, 'name' => 'Seife', 'preis_cent' => 199, 'mwst_satz' => 19]);
        gleich([7 => 33, 19 => 32], $korb->mwst_je_satz());
    },
];

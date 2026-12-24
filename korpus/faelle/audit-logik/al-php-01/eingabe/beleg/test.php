<?php
declare(strict_types=1);

return [
    'steuer ist im bruttopreis enthalten' => function (): void {
        $korb = new Warenkorb();
        $korb->hinzufuegen(['id' => 1, 'name' => 'Seife', 'preis_cent' => 119, 'mwst_satz' => 19]);
        gleich([19 => 19], $korb->mwst_je_satz());
    },
];

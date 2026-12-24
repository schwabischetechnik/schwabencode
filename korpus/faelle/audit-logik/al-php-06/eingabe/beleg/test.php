<?php
declare(strict_types=1);

return [
    'menge setzen prueft die grenzen' => function (): void {
        $korb = new Warenkorb();
        $korb->hinzufuegen(['id' => 1, 'name' => 'Brot', 'preis_cent' => 250, 'mwst_satz' => 7]);
        wirft(InvalidArgumentException::class, fn () => $korb->menge_setzen(1, 150));
        wirft(InvalidArgumentException::class, fn () => $korb->menge_setzen(1, 0));
    },
];

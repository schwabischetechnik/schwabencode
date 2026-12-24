<?php
declare(strict_types=1);

$brot = ['id' => 1, 'name' => 'Brot', 'preis_cent' => 250, 'mwst_satz' => 7];
$seife = ['id' => 2, 'name' => 'Seife', 'preis_cent' => 199, 'mwst_satz' => 19];

return [
    'summe ohne rabatt' => function () use ($brot, $seife): void {
        $korb = new Warenkorb();
        $korb->hinzufuegen($brot, 2);
        $korb->hinzufuegen($seife);
        gleich(699, $korb->summe_cent());
    },
    'gleicher artikel wird zusammengefasst' => function () use ($brot): void {
        $korb = new Warenkorb();
        $korb->hinzufuegen($brot);
        $korb->hinzufuegen($brot, 3);
        gleich(1, count($korb->positionen()));
        gleich(4, $korb->positionen()[0]['menge']);
    },
    'menge null abgelehnt' => function () use ($brot): void {
        wirft(InvalidArgumentException::class, fn () => (new Warenkorb())->hinzufuegen($brot, 0));
    },
    'hoechstmenge' => function () use ($brot): void {
        $korb = new Warenkorb();
        $korb->hinzufuegen($brot, 99);
        wirft(InvalidArgumentException::class, fn () => $korb->hinzufuegen($brot));
    },
    'unbekannter satz' => function () use ($brot): void {
        $falsch = ['mwst_satz' => 16] + $brot;
        wirft(InvalidArgumentException::class, fn () => (new Warenkorb())->hinzufuegen($falsch));
    },
    'entfernen' => function () use ($brot): void {
        $korb = new Warenkorb();
        $korb->hinzufuegen($brot, 2);
        $korb->entfernen(1);
        gleich(250, $korb->summe_cent());
        $korb->entfernen(1, 5);
        gleich(true, $korb->ist_leer());
        $korb->entfernen(42);
    },
    'rabatt wird abgerundet' => function () use ($seife): void {
        $korb = new Warenkorb();
        $korb->hinzufuegen($seife);
        $korb->rabatt_setzen(10);
        gleich(19, $korb->rabatt_cent());
        gleich(180, $korb->summe_cent());
    },
    'rabatt grenzen' => function (): void {
        $korb = new Warenkorb();
        $korb->rabatt_setzen(50);
        wirft(InvalidArgumentException::class, fn () => $korb->rabatt_setzen(51));
        wirft(InvalidArgumentException::class, fn () => $korb->rabatt_setzen(-1));
    },
    'mwst je satz' => function () use ($brot, $seife): void {
        $korb = new Warenkorb();
        $korb->hinzufuegen($brot, 2);
        $korb->hinzufuegen($seife);
        gleich([7 => 33, 19 => 32], $korb->mwst_je_satz());
    },
    'euro' => function (): void {
        gleich('0,05 €', euro(5));
        gleich('12,50 €', euro(1250));
        gleich('-0,75 €', euro(-75));
    },
];

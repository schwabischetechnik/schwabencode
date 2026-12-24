<?php
declare(strict_types=1);

return [
    'artikel ohne bestand meldet sich' => function (): void {
        $seife = ['id' => 2, 'name' => 'Seife', 'preis_cent' => 199, 'mwst_satz' => 19, 'bestand' => 0];
        wirft(InvalidArgumentException::class, fn () => (new Warenkorb())->hinzufuegen($seife));
    },
];

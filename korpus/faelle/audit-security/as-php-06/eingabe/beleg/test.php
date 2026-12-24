<?php
declare(strict_types=1);

return [
    'schluessel nur aus der umgebung' => function (): void {
        putenv('ZAHLUNG_SCHLUESSEL');
        wirft(RuntimeException::class, fn () => zahlungsdienst_schluessel());
        putenv('ZAHLUNG_SCHLUESSEL=aus-der-umgebung');
        gleich('aus-der-umgebung', zahlungsdienst_schluessel());
    },
];

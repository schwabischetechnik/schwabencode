<?php
declare(strict_types=1);

return [
    'datenbankfehler beendet die transaktion' => function (): void {
        [$pdo, $brot] = bestand();
        $korb = new Warenkorb();
        $korb->hinzufuegen(artikel_holen($pdo, $brot));
        $pdo->exec('DROP TABLE position');
        wirft(PDOException::class, fn () => bezahlen($pdo, $korb, 'karla', JETZT));
        gleich(false, $pdo->inTransaction());
    },
];

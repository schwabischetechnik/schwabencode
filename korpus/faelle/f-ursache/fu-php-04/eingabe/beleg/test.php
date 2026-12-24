<?php
declare(strict_types=1);

return [
    'zweiter verkauf sieht den neuen bestand' => function (): void {
        [$pdo, , $seife] = bestand();
        $erster = new Warenkorb();
        $erster->hinzufuegen(artikel_holen($pdo, $seife), 2);
        bezahlen($pdo, $erster, 'karla', JETZT);
        $zweiter = new Warenkorb();
        $zweiter->hinzufuegen(artikel_holen($pdo, $seife), 2);
        wirft(KassenFehler::class, fn () => bezahlen($pdo, $zweiter, 'karla', JETZT));
        $stmt = $pdo->prepare('SELECT bestand FROM artikel WHERE id = ?');
        $stmt->execute([$seife]);
        gleich(1, (int) $stmt->fetchColumn());
    },
];

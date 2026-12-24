<?php
declare(strict_types=1);

return [
    'bezahlen bucht bestand ab' => function (): void {
        [$pdo, $brot, $seife] = bestand();
        $korb = new Warenkorb();
        $korb->hinzufuegen(artikel_holen($pdo, $brot), 2);
        $korb->hinzufuegen(artikel_holen($pdo, $seife));
        $beleg = bezahlen($pdo, $korb, 'karla', JETZT);
        gleich(8, (int) artikel_holen($pdo, $brot)['bestand']);
        gleich(2, (int) artikel_holen($pdo, $seife)['bestand']);
        gleich(699, (int) beleg_holen($pdo, $beleg)['summe_cent']);
        gleich(2, count(beleg_holen($pdo, $beleg)['positionen']));
    },
    'leerer korb' => function (): void {
        [$pdo] = bestand();
        wirft(KassenFehler::class, fn () => bezahlen($pdo, new Warenkorb(), 'karla', JETZT));
    },
    'bestand reicht nicht und nichts wird gebucht' => function (): void {
        [$pdo, $brot, $seife] = bestand();
        $korb = new Warenkorb();
        $korb->hinzufuegen(artikel_holen($pdo, $brot));
        $korb->hinzufuegen(artikel_holen($pdo, $seife), 4);
        wirft(KassenFehler::class, fn () => bezahlen($pdo, $korb, 'karla', JETZT));
        gleich(10, (int) artikel_holen($pdo, $brot)['bestand']);
        gleich(0, tagesumsatz_cent($pdo, '2026-03-02'));
    },
    'deaktivierter artikel' => function (): void {
        [$pdo, $brot] = bestand();
        $korb = new Warenkorb();
        $korb->hinzufuegen(artikel_holen($pdo, $brot));
        artikel_deaktivieren($pdo, $brot);
        wirft(KassenFehler::class, fn () => bezahlen($pdo, $korb, 'karla', JETZT));
    },
    'storno gibt bestand zurueck' => function (): void {
        [$pdo, $brot] = bestand();
        $korb = new Warenkorb();
        $korb->hinzufuegen(artikel_holen($pdo, $brot), 3);
        $beleg = bezahlen($pdo, $korb, 'karla', JETZT);
        stornieren($pdo, $beleg, '2026-03-02 10:15:00');
        gleich(10, (int) artikel_holen($pdo, $brot)['bestand']);
        gleich(0, tagesumsatz_cent($pdo, '2026-03-02'));
        wirft(KassenFehler::class, fn () => stornieren($pdo, $beleg, '2026-03-02 10:16:00'));
    },
    'stornofrist' => function (): void {
        [$pdo, $brot] = bestand();
        $korb = new Warenkorb();
        $korb->hinzufuegen(artikel_holen($pdo, $brot));
        $beleg = bezahlen($pdo, $korb, 'karla', JETZT);
        wirft(KassenFehler::class, fn () => stornieren($pdo, $beleg, '2026-03-02 10:15:01'));
    },
    'tagesumsatz' => function (): void {
        [$pdo, $brot] = bestand();
        $korb = new Warenkorb();
        $korb->hinzufuegen(artikel_holen($pdo, $brot));
        bezahlen($pdo, $korb, 'karla', JETZT);
        bezahlen($pdo, $korb, 'karla', '2026-03-03 09:00:00');
        gleich(250, tagesumsatz_cent($pdo, '2026-03-02'));
    },
    'belegtext' => function (): void {
        [$pdo, $brot] = bestand();
        $korb = new Warenkorb();
        $korb->hinzufuegen(artikel_holen($pdo, $brot), 2);
        $text = belegtext($pdo, bezahlen($pdo, $korb, 'karla', JETZT));
        gleich(true, str_contains($text, ' 2 x Brot'));
        gleich(true, str_contains($text, '5,00 €'));
    },
];

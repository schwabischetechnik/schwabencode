<?php
declare(strict_types=1);

return [
    'suchtext ist kein sql' => function (): void {
        [$pdo] = bestand();
        [$status, $inhalt] = bearbeiten($pdo, 'suchen', ['text' => "' OR 1=1 --"], KASSE, JETZT);
        gleich([200, []], [$status, $inhalt['artikel'] ?? null]);
    },
];

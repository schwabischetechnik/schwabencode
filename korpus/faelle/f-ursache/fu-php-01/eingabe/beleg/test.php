<?php
declare(strict_types=1);

return [
    'kleine negative betraege mit minus' => function (): void {
        gleich('-0,75 €', euro(-75));
        gleich('-12,50 €', euro(-1250));
    },
];

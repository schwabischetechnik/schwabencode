#!/bin/bash
# SPDX-License-Identifier: EUPL-1.2
# Startet den SSH-Server des Testziels. Die öffentlichen Schlüssel kommen aus /schluessel.
set -euo pipefail

if [ ! -f /schluessel/test.pub ]; then
    echo "Kein öffentlicher Schlüssel in /schluessel/test.pub (werkzeuge/testschluessel.sh zuerst)." >&2
    exit 1
fi

install -d -m 0700 -o ziel -g ziel /home/ziel/.ssh
install -m 0600 -o ziel -g ziel /schluessel/test.pub /home/ziel/.ssh/authorized_keys

# Zugriff auf den Docker-Steuerkanal für den Nutzer "ziel" (nur Testumgebung).
if [ -S /var/run/docker.sock ]; then
    gruppe="$(stat -c %g /var/run/docker.sock)"
    getent group "$gruppe" >/dev/null || groupadd -g "$gruppe" dockerhost
    usermod -aG "$(getent group "$gruppe" | cut -d: -f1)" ziel
fi

ssh-keygen -A
exec /usr/sbin/sshd -D -e -o PasswordAuthentication=no -o PermitRootLogin=no -o AllowUsers=ziel

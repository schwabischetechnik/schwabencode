// SPDX-License-Identifier: EUPL-1.2
(() => {
    function verbinden() {
        const stand = document.querySelector("#chat-stand[data-strom]");
        if (!stand) return;
        const status = stand.querySelector('[role="status"]');
        const antwort = stand.querySelector("#chat-antwort");
        if (!status || !antwort) return;

        const strom = new EventSource(stand.dataset.strom);
        strom.addEventListener("status", (ereignis) => {
            status.textContent = ereignis.data;
        });
        strom.addEventListener("stueck", (ereignis) => {
            antwort.textContent += ereignis.data;
        });

        function nachladen() {
            strom.close();
            htmx.ajax("GET", location.pathname, {
                target: "#chat-stand",
                select: "#chat-stand",
                swap: "outerHTML",
            }).then(verbinden);
        }

        strom.addEventListener("ende", nachladen);
        strom.addEventListener("fehler", nachladen);
    }

    verbinden();
})();

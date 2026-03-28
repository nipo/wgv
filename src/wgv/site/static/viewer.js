"use strict";

(async function() {
    // Load board data
    const boardData = await fetch("data/board.json").then(r => r.json());
    let components = [];
    try {
        components = await fetch("data/components.json").then(r => r.json());
    } catch (e) {
        // No component data — that's fine
    }

    // --- Map setup ---
    // Custom CRS: Y increases downward (matching tile rendering), and scaled
    // so that world_size_mm maps to 256 pixels at zoom 0 (one tile = world).
    const scale = 256 / boardData.world_size;
    const YDownCRS = L.extend({}, L.CRS.Simple, {
        transformation: new L.Transformation(scale, 0, scale, 0)
    });

    const bounds = L.latLngBounds(
        L.latLng(0, 0),
        L.latLng(boardData.world_size, boardData.world_size)
    );

    const map = L.map("map", {
        crs: YDownCRS,
        minZoom: boardData.zoom_min,
        maxZoom: boardData.zoom_max + 2,  // allow upscaling beyond native
        maxBounds: bounds.pad(0.1),
        zoomSnap: 0.5,
        zoomDelta: 0.5,
        attributionControl: false,
    });

    // Fit the board area (may not fill the whole world square)
    const boardBounds = L.latLngBounds(
        L.latLng(boardData.board_y, boardData.board_x),
        L.latLng(boardData.board_y + boardData.board_h, boardData.board_x + boardData.board_w)
    );
    map.fitBounds(boardBounds, { padding: [20, 20] });

    // --- Tile layers (one per gerber layer) ---
    const tileLayers = {};
    for (const layer of boardData.layers) {
        tileLayers[layer.id] = L.tileLayer("tiles/" + layer.id + "/{z}/{x}/{y}.png", {
            tileSize: 256,
            bounds: bounds,
            maxNativeZoom: boardData.zoom_max,
            minNativeZoom: boardData.zoom_min,
            opacity: 1.0,
            errorTileUrl: "",
        });
    }

    // --- Layer control panel ---
    const layerList = document.getElementById("layer-list");
    for (const layer of boardData.layers) {
        const div = document.createElement("div");
        div.className = "layer-item";

        const cb = document.createElement("input");
        cb.type = "checkbox";
        cb.id = "layer-cb-" + layer.id;
        cb.checked = layer.default_visible_top;
        cb.addEventListener("change", function() {
            if (this.checked) {
                tileLayers[layer.id].addTo(map);
            } else {
                map.removeLayer(tileLayers[layer.id]);
            }
        });

        const swatch = document.createElement("span");
        swatch.className = "layer-swatch";
        const [r, g, b, a] = layer.color;
        swatch.style.background = `rgba(${r},${g},${b},${a / 255})`;

        const name = document.createElement("span");
        name.className = "layer-name";
        name.textContent = layer.display_name;
        name.title = layer.display_name;

        div.appendChild(cb);
        div.appendChild(swatch);
        div.appendChild(name);
        layerList.appendChild(div);

        // Add default-visible layers to map
        if (layer.default_visible_top) {
            tileLayers[layer.id].addTo(map);
        }
    }

    // --- View toggle (Top / Bottom) ---
    let currentView = "top";
    const btnTop = document.getElementById("btn-top");
    const btnBottom = document.getElementById("btn-bottom");
    const mapEl = document.getElementById("map");

    function setView(view) {
        currentView = view;
        btnTop.classList.toggle("active", view === "top");
        btnBottom.classList.toggle("active", view === "bottom");

        if (view === "bottom") {
            mapEl.classList.add("flipped");
        } else {
            mapEl.classList.remove("flipped");
        }

        // Update layer checkboxes to default visibility for the view
        for (const layer of boardData.layers) {
            const defaultOn = view === "top"
                ? layer.default_visible_top
                : layer.default_visible_bottom;
            const cb = document.getElementById("layer-cb-" + layer.id);
            cb.checked = defaultOn;
            if (defaultOn) {
                tileLayers[layer.id].addTo(map);
            } else {
                map.removeLayer(tileLayers[layer.id]);
            }
        }

        // Update component markers for correct side
        updateComponentMarkers();
    }

    btnTop.addEventListener("click", () => setView("top"));
    btnBottom.addEventListener("click", () => setView("bottom"));

    // --- Component overlay ---
    const componentLayer = L.layerGroup().addTo(map);
    const componentMarkers = {};

    function updateComponentMarkers() {
        componentLayer.clearLayers();
        for (const comp of components) {
            const latlng = L.latLng(comp.y, comp.x);
            const marker = L.circleMarker(latlng, {
                radius: 4,
                color: "#ffcc00",
                fillColor: "#ffcc00",
                fillOpacity: 0.7,
                weight: 1,
            });

            marker.bindTooltip(comp.ref, { direction: "top", offset: [0, -6] });
            marker.bindPopup(
                `<b>${comp.ref}</b><br>` +
                (comp.value ? `Value: ${comp.value}<br>` : "") +
                (comp.footprint ? `Footprint: ${comp.footprint}<br>` : "") +
                (comp.side ? `Side: ${comp.side}` : "")
            );

            componentLayer.addLayer(marker);
            componentMarkers[comp.ref] = { marker, latlng, data: comp };
        }
    }

    if (components.length > 0) {
        updateComponentMarkers();
    }

    // --- Search ---
    const searchInput = document.getElementById("search-input");
    const searchResults = document.getElementById("search-results");
    let highlightedMarker = null;

    searchInput.addEventListener("input", function() {
        const query = this.value.trim().toLowerCase();
        searchResults.innerHTML = "";

        if (!query) return;

        const matches = components.filter(c =>
            c.ref.toLowerCase().includes(query) ||
            (c.value && c.value.toLowerCase().includes(query))
        ).slice(0, 20);

        for (const comp of matches) {
            const div = document.createElement("div");
            div.className = "search-result";
            div.innerHTML = `<span class="ref">${comp.ref}</span>` +
                (comp.value ? `<span class="value">${comp.value}</span>` : "");
            div.addEventListener("click", () => focusComponent(comp.ref));
            searchResults.appendChild(div);
        }
    });

    function focusComponent(ref) {
        const entry = componentMarkers[ref];
        if (!entry) return;

        // Clear previous highlight
        if (highlightedMarker) {
            map.removeLayer(highlightedMarker);
        }

        // Zoom to component
        map.setView(entry.latlng, boardData.zoom_max, { animate: true });

        // Open popup
        entry.marker.openPopup();

        // Add highlight ring
        highlightedMarker = L.circleMarker(entry.latlng, {
            radius: 12,
            color: "#ff4444",
            fillColor: "transparent",
            weight: 3,
        }).addTo(map);

        // Clear search
        searchInput.value = "";
        searchResults.innerHTML = "";
    }

    // Close highlight on map click
    map.on("click", function() {
        if (highlightedMarker) {
            map.removeLayer(highlightedMarker);
            highlightedMarker = null;
        }
    });

    // --- Board info ---
    const boardInfo = document.getElementById("board-info");
    boardInfo.textContent = `${boardData.board_name} — ${boardData.board_w.toFixed(1)} × ${boardData.board_h.toFixed(1)} mm`;
    if (boardData.generator) {
        boardInfo.textContent += ` (${boardData.generator})`;
    }

    // --- Panel toggle ---
    const panel = document.getElementById("panel");
    const panelToggle = document.getElementById("panel-toggle");
    panelToggle.addEventListener("click", function() {
        panel.style.display = panel.style.display === "none" ? "" : "none";
        this.textContent = panel.style.display === "none" ? "☰" : "✕";
    });

})();

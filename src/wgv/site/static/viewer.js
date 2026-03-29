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
        maxZoom: boardData.zoom_max + 2,
        maxBounds: bounds.pad(0.1),
        zoomSnap: 0.5,
        zoomDelta: 0.5,
        attributionControl: false,
    });

    // Fit the board area
    const boardBounds = L.latLngBounds(
        L.latLng(boardData.board_y, boardData.board_x),
        L.latLng(boardData.board_y + boardData.board_h, boardData.board_x + boardData.board_w)
    );
    map.fitBounds(boardBounds, { padding: [20, 20] });

    let flipped = false;

    // Custom TileLayer: wraps tile images in a div for CSS flip,
    // and remaps tile X index when flipped for correct mirroring.
    const FlippableLayer = L.TileLayer.extend({
        createTile: function(coords, done) {
            const wrapper = document.createElement("div");
            wrapper.className = "tile-wrapper";
            wrapper.style.width = "256px";
            wrapper.style.height = "256px";
            wrapper.style.overflow = "hidden";

            const img = document.createElement("img");
            img.className = "tile-img";
            img.alt = "";
            img.setAttribute("role", "presentation");

            // When flipped, fetch the horizontally mirrored tile
            const url = this._getFlippedUrl(coords);

            img.onload = function() { done(null, wrapper); };
            img.onerror = function() { img.style.display = "none"; done(null, wrapper); };
            img.src = url;

            wrapper.appendChild(img);
            return wrapper;
        },
        _getFlippedUrl: function(coords) {
            if (flipped) {
                const maxTile = Math.pow(2, coords.z) - 1;
                const flippedCoords = {x: maxTile - coords.x, y: coords.y, z: coords.z};
                return L.TileLayer.prototype.getTileUrl.call(this, flippedCoords);
            }
            return this.getTileUrl(coords);
        }
    });

    // --- Tile layers (one per gerber layer) ---
    const tileLayers = {};
    for (const layer of boardData.layers) {
        tileLayers[layer.id] = new FlippableLayer(
            "tiles/" + layer.id + "/{z}/{x}/{y}.png", {
                tileSize: 256,
                bounds: bounds,
                maxNativeZoom: boardData.zoom_max,
                minNativeZoom: boardData.zoom_min,
                opacity: 1.0,
                errorTileUrl: "",
            }
        );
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

    // Add "Components" pseudo-layer to the layer panel
    let componentsVisible = true;
    {
        const div = document.createElement("div");
        div.className = "layer-item";
        const cb = document.createElement("input");
        cb.type = "checkbox";
        cb.id = "layer-cb-components";
        cb.checked = true;
        cb.addEventListener("change", function() {
            componentsVisible = this.checked;
            if (componentsVisible) {
                componentLayer.addTo(map);
            } else {
                map.removeLayer(componentLayer);
            }
        });
        const swatch = document.createElement("span");
        swatch.className = "layer-swatch";
        swatch.style.background = "rgba(255,204,0,0.7)";
        const name = document.createElement("span");
        name.className = "layer-name";
        name.textContent = "Components";
        name.title = "Components";
        div.appendChild(cb);
        div.appendChild(swatch);
        div.appendChild(name);
        layerList.appendChild(div);
    }

    // --- View toggle (Top / Bottom) ---
    let currentView = "top";
    const btnTop = document.getElementById("btn-top");
    const btnBottom = document.getElementById("btn-bottom");

    function setView(view) {
        currentView = view;
        flipped = (view === "bottom");
        btnTop.classList.toggle("active", view === "top");
        btnBottom.classList.toggle("active", view === "bottom");

        // Toggle CSS flip on individual tile images and overlay pane
        document.getElementById("map").classList.toggle("flipped", flipped);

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

        // Update component markers for flipped view
        updateComponentMarkers();
        // Respect component layer visibility
        if (componentsVisible) {
            componentLayer.addTo(map);
        } else {
            map.removeLayer(componentLayer);
        }
    }

    btnTop.addEventListener("click", () => setView("top"));
    btnBottom.addEventListener("click", () => setView("bottom"));

    // --- Board outline debug rectangle ---
    L.rectangle(boardBounds, {
        color: "#00ff00",
        weight: 2,
        fill: false,
        dashArray: "6 4",
    }).addTo(map);

    // --- Component overlay ---
    const componentLayer = L.layerGroup().addTo(map);
    const componentMarkers = {};
    // Board center X in tile space for mirroring
    const boardCenterX = boardData.board_x + boardData.board_w / 2;

    // Live placement offset (in mm, applied as gerber-space correction)
    // Positive dX = shift components right in gerber space = right in tile space
    // Positive dY = shift components up in gerber space = up on screen = negative tile Y
    let liveOffsetX = 0;
    let liveOffsetY = 0;

    function updateComponentMarkers() {
        componentLayer.clearLayers();
        Object.keys(componentMarkers).forEach(k => delete componentMarkers[k]);

        const viewSide = flipped ? "bottom" : "top";
        for (const comp of components) {
            if (!("x" in comp)) continue;
            // Only show components matching the current view side
            const compSide = comp.side || "top";
            if (compSide !== viewSide) continue;
            // Apply live offset (in tile space: dX direct, dY negated)
            let cx = comp.x + liveOffsetX;
            let cy = comp.y - liveOffsetY;
            if (flipped) {
                // Mirror X around board center
                cx = 2 * boardCenterX - cx;
            }
            const latlng = L.latLng(cy, cx);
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
        // Switch to the component's side if needed
        const comp = components.find(c => c.ref === ref);
        if (comp) {
            const compSide = comp.side || "top";
            const neededView = compSide === "bottom" ? "bottom" : "top";
            if (currentView !== neededView) {
                setView(neededView);
            }
        }

        const entry = componentMarkers[ref];
        if (!entry) return;

        if (highlightedMarker) {
            map.removeLayer(highlightedMarker);
        }

        map.setView(entry.latlng, boardData.zoom_max, { animate: true });
        entry.marker.openPopup();

        highlightedMarker = L.circleMarker(entry.latlng, {
            radius: 12,
            color: "#ff4444",
            fillColor: "transparent",
            weight: 3,
        }).addTo(map);

        searchInput.value = "";
        searchResults.innerHTML = "";
    }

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

    // --- Placement offset controls ---
    const offsetXInput = document.getElementById("offset-x");
    const offsetYInput = document.getElementById("offset-y");

    function applyOffset() {
        liveOffsetX = parseFloat(offsetXInput.value) || 0;
        liveOffsetY = parseFloat(offsetYInput.value) || 0;
        updateComponentMarkers();
        if (componentsVisible) {
            componentLayer.addTo(map);
        }
    }

    offsetXInput.addEventListener("change", applyOffset);
    offsetYInput.addEventListener("change", applyOffset);

    for (const btn of document.querySelectorAll(".offset-btn")) {
        btn.addEventListener("click", function() {
            const axis = this.dataset.axis;
            const dir = parseFloat(this.dataset.dir);
            const input = axis === "x" ? offsetXInput : offsetYInput;
            input.value = (parseFloat(input.value) || 0) + dir * parseFloat(input.step);
            applyOffset();
        });
    }

    document.getElementById("offset-reset").addEventListener("click", function() {
        offsetXInput.value = "0";
        offsetYInput.value = "0";
        applyOffset();
    });

    // --- Cursor position display ---
    const cursorPosEl = document.getElementById("cursor-pos");

    // Convert tile-space latLng to board-relative mm.
    // Tile space: X = gerber_x - tile_origin_x, Y = tile_origin_y_top - gerber_y
    // Board-relative: X from board left edge, Y from board top edge
    function tileToBoard(latlng) {
        const tx = latlng.lng;  // tile space X
        const ty = latlng.lat;  // tile space Y
        const bx = tx - boardData.board_x;          // mm from board left
        const by = ty - boardData.board_y;           // mm from board top
        return { x: bx, y: by };
    }

    function fmtMm(v) { return v.toFixed(2); }
    function fmtMil(v) { return (v / 0.0254).toFixed(1); }

    map.on("mousemove", function(e) {
        const p = tileToBoard(e.latlng);
        cursorPosEl.textContent =
            `X: ${fmtMm(p.x)} mm (${fmtMil(p.x)} mil)  ` +
            `Y: ${fmtMm(p.y)} mm (${fmtMil(p.y)} mil)`;
    });

    map.on("mouseout", function() {
        cursorPosEl.textContent = "--";
    });

    // --- Distance measurement tool (right-click) ---
    const measureInfoEl = document.getElementById("measure-info");
    let measureStart = null;
    let measureLine = null;
    let measureMarkers = null;

    function clearMeasure() {
        measureStart = null;
        if (measureLine) { map.removeLayer(measureLine); measureLine = null; }
        if (measureMarkers) { map.removeLayer(measureMarkers); measureMarkers = null; }
        measureInfoEl.textContent = "";
    }

    function updateMeasureLine(endLatLng) {
        if (!measureStart) return;
        if (measureLine) map.removeLayer(measureLine);
        if (measureMarkers) map.removeLayer(measureMarkers);

        measureLine = L.polyline([measureStart, endLatLng], {
            color: "#ff4444",
            weight: 2,
            dashArray: "6 4",
        }).addTo(map);

        measureMarkers = L.layerGroup([
            L.circleMarker(measureStart, { radius: 4, color: "#ff4444", fillOpacity: 1, weight: 0 }),
            L.circleMarker(endLatLng, { radius: 4, color: "#ff4444", fillOpacity: 1, weight: 0 }),
        ]).addTo(map);

        const p1 = tileToBoard(measureStart);
        const p2 = tileToBoard(endLatLng);
        const dx = p2.x - p1.x;
        const dy = p2.y - p1.y;
        const dist = Math.sqrt(dx * dx + dy * dy);
        measureInfoEl.innerHTML =
            `d: ${fmtMm(dist)} mm (${fmtMil(dist)} mil) &nbsp; ` +
            `dx: ${fmtMm(dx)} &nbsp; dy: ${fmtMm(dy)}`;
    }

    map.on("contextmenu", function(e) {
        e.originalEvent.preventDefault();

        if (!measureStart) {
            // First click: set start point, clear previous
            clearMeasure();
            measureStart = e.latlng;
            measureInfoEl.textContent = "Right-click to set end point...";
        } else {
            // Second click: finalize
            updateMeasureLine(e.latlng);
            measureStart = null;
        }
    });

    // Live rubber-band while measuring
    map.on("mousemove", function(e) {
        if (measureStart) {
            updateMeasureLine(e.latlng);
        }
    });

    document.addEventListener("keydown", function(e) {
        if (e.key === "Escape") {
            clearMeasure();
        }
    });

    // --- Panel toggle ---
    const panel = document.getElementById("panel");
    const panelToggle = document.getElementById("panel-toggle");
    panelToggle.addEventListener("click", function() {
        panel.style.display = panel.style.display === "none" ? "" : "none";
        this.textContent = panel.style.display === "none" ? "☰" : "✕";
    });

})();

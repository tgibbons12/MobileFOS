(() => {
  const plural = (count, label) => count.toLocaleString() + ' ' + label + (count === 1 ? '' : 's');
  const typeLabels = {mainline:'Mainline', regional:'Regional', corvus:'Corvus Part 135', other:'Other airlines'};
  const operatorTones = {NAC:'blue', EMY:'teal', RBD:'purple', PGM:'pink', SSX:'cyan',
    RVF:'orange', PFT:'green', AAH:'violet', AUR:'red'};
  const serviceTones = {mainline:'blue', regional:'green', corvus:'orange', other:'purple'};
  const airlineTones = {'Northern Airways':'blue', Corvus:'orange', Pioneer:'green',
    'Aloha Airlines':'purple', Aurora:'pink'};
  // Keep the viewport numerically stable when its span is tiny relative to its coordinates.
  const maxZoom = 1 / Math.sqrt(Number.EPSILON);
  const airlineName = (airlines, operator, marketing) => marketing
    ? airlines[marketing] || marketing
    : airlines[operator] || operator;
  let loadRevision = 0, labelObserver;

  function optionList(select, entries, prompt) {
    select.replaceChildren(new Option(prompt, ''));
    for (const [value, label] of entries) select.add(new Option(label, value));
  }

  function control(container, label, entries, prompt) {
    const wrapper = document.createElement('label');
    wrapper.textContent = label;
    const select = document.createElement('select');
    optionList(select, entries, prompt);
    wrapper.append(select);
    container.append(wrapper);
    return select;
  }

  function element(parent, name, attributes) {
    const node = document.createElementNS('http://www.w3.org/2000/svg', name);
    for (const [key, value] of Object.entries(attributes)) node.setAttribute(key, value);
    parent.append(node);
    return node;
  }

  function project([lon, lat], {center, span, height}) {
    const mercator = degrees => Math.log(Math.tan(Math.PI / 4 + degrees * Math.PI / 360));
    return [400 + (lon - center[0]) * 800 / span,
      height / 2 - (mercator(lat) - mercator(center[1])) * 800 * 180 / (Math.PI * span)];
  }

  function filterDepartures(data) {
    const regional = new Set(data.regional);
    return data.departures.map(row => {
      const [from, to, operator, , , eqp, aircraft, marketing] = row;
      const service = operator === 'NAC' ? 'mainline' : regional.has(operator) ? 'regional'
        : operator === 'RVF' ? 'corvus' : 'other';
      const brand = airlineName(data.airlines, operator, marketing);
      return {row, brand, service, options:{
        from:[from], to:[to], operator:[operator], airline:[brand], service:[service],
        city:[data.stations[from]?.city, data.stations[to]?.city].filter(Boolean),
        eqp:[eqp && 'family:' + eqp, aircraft && 'aircraft:' + aircraft].filter(Boolean),
      }};
    });
  }

  function matchingDepartures(departures, filters, keys) {
    const matches = [];
    const available = Object.fromEntries(keys.map(key => [key, new Set()]));
    const active = keys.filter(key => filters[key]);
    for (const flight of departures) {
      const mismatches = active.filter(key => !flight.options[key].includes(filters[key]));
      if (mismatches.length > 1) continue;
      if (!mismatches.length) matches.push(flight);
      // Ignore a control's own selection when finding alternatives for it.
      for (const key of mismatches.length ? mismatches : keys) {
        for (const option of flight.options[key]) available[key].add(option);
      }
    }
    return {matches, available};
  }

  function routeGroups(departures) {
    const groups = new Map();
    const seen = new Set();
    for (const {row, brand, service} of departures) {
      const [origin, destination, operator, number, departure, , , marketing] = row;
      // Equipment substitutions share a flight identity. Apply EQP first so each
      // published equipment option remains discoverable without inflating frequency.
      const identity = [origin, destination, operator, number, departure].join('|');
      const [from, to] = [origin, destination].sort();
      const key = from + '|' + to;
      if (!groups.has(key)) {
        groups.set(key, {from, destination:to, count:0, mix:new Map(), operators:new Map(),
          directions:new Map(), brands:new Set(), codeshares:new Map()});
      }
      const route = groups.get(key);
      route.brands.add(brand);
      if (marketing) {
        if (!route.codeshares.has(origin)) route.codeshares.set(origin, new Set());
        route.codeshares.get(origin).add(operator + ' for ' + brand);
      }
      if (seen.has(identity)) continue;
      seen.add(identity);
      route.count++;
      route.mix.set(service, (route.mix.get(service) || 0) + 1);
      route.operators.set(operator, (route.operators.get(operator) || 0) + 1);
      if (!route.directions.has(origin)) route.directions.set(origin, new Map());
      const direction = route.directions.get(origin);
      direction.set(operator, (direction.get(operator) || 0) + 1);
    }
    return groups;
  }

  function routeColor(route, mode) {
    if (mode === 'operator') {
      if (route.operators.size > 1) return ['gray', 'Multiple operators'];
      const [operator] = route.operators.keys();
      return [operatorTones[operator] || 'gray', operator];
    }
    if (mode === 'service') {
      if (route.mix.size > 1) return ['pink', 'Mixed service'];
      const [type] = route.mix.keys();
      return [serviceTones[type], typeLabels[type]];
    }
    if (route.brands.size > 1) return ['gray', 'Multiple airlines'];
    const [brand] = route.brands;
    return [airlineTones[brand] || 'gray', brand];
  }

  function renderMap(root, data, maps) {
    root.innerHTML = `<div class="network-fields network-map-fields"></div>
      <p class="network-map-status" role="status"></p>
      <div class="network-map-workspace">
        <div class="network-map-toolbar">
          <div class="network-map-buttons" aria-label="Map navigation">
            <button type="button" data-map-action="in" aria-label="Zoom in">+</button>
            <button type="button" data-map-action="out" aria-label="Zoom out">−</button>
            <button type="button" data-map-action="reset">Reset</button>
            <button type="button" data-map-action="fullscreen">Full screen</button>
          </div>
          <div class="network-map-options">
            <div class="network-map-color"></div>
            <fieldset class="network-map-labels">
              <legend>Labels</legend>
              <label><input type="checkbox" data-map-label="airport" checked> Airports</label>
              <label><input type="checkbox" data-map-label="frequency"> Frequency</label>
            </fieldset>
          </div>
        </div>
        <svg class="network-route-map" tabindex="0" role="img" aria-label="Route map. Drag to pan, or use arrow keys. Use plus and minus to zoom."></svg>
        <p class="network-map-legend"></p>
        <div class="network-fields network-map-inspect"></div>
        <p class="network-map-detail" aria-live="polite"></p>
      </div>
      <details><summary>How frequencies are counted</summary>
        <p>Frequency counts distinct timed passenger departures in the saved Smart Routes timetable. Flights with alternate equipment count once. Operating days are unavailable.</p>
        <p>OPR filters the operating carrier. Airline uses the marketing carrier when specified, such as Aurora when OPR is SSX and CS is AUR. A standalone regional code uses its existing airline group.</p>
        <p>Each airport pair has one line. Its width shows combined departures in the directions that match your filters. Inspect a route to see each direction separately.</p>
        <p>Basemap from Natural Earth and US Atlas. Airport coordinates from airportsdata.</p>
      </details>`;
    const panel = root.querySelector('.network-map-fields');
    const svg = root.querySelector('svg');
    const status = root.querySelector('.network-map-status');
    const detail = root.querySelector('.network-map-detail');
    const legend = root.querySelector('.network-map-legend');
    const stationLabel = code => [code, data.stations[code]?.city].filter(Boolean).join(' · ');
    const departures = filterDepartures(data);
    const facets = {
      airline:['Airline', 'All airlines'],
      city:['City at either end', 'All cities'],
      from:['From airport', 'Any origin', stationLabel],
      to:['To airport', 'Any destination', stationLabel],
      operator:['OPR', 'All operators'],
      eqp:['EQP or aircraft', 'All equipment', value => value.startsWith('family:')
        ? 'EQP ' + value.slice(7) : 'Aircraft ' + value.slice(9)],
      service:['Service', 'All service types', value => typeLabels[value]],
    };
    const facetKeys = Object.keys(facets);
    const controls = Object.fromEntries(Object.entries(facets).map(([key, [label, prompt]]) =>
      [key, control(panel, label, [], prompt)]));
    controls.extent = control(panel, 'Map extent', [['world','World'],['east','Eastern US']], 'Choose an extent');
    controls.extent.remove(0);
    const inspect = control(root.querySelector('.network-map-inspect'), 'Inspect route', [], 'All matching routes');
    const workspace = root.querySelector('.network-map-workspace');
    const colorMode = control(root.querySelector('.network-map-color'), 'Color by',
      [['service','Service type'],['airline','Airline'],['operator','Operator (OPR)']], 'Choose colors');
    colorMode.remove(0);
    const actions = Object.fromEntries([...workspace.querySelectorAll('[data-map-action]')]
      .map(button => [button.dataset.mapAction, button]));
    const labelOptions = Object.fromEntries([...workspace.querySelectorAll('[data-map-label]')]
      .map(input => [input.dataset.mapLabel, input]));
    const pointers = new Map();
    let mapLabels = [], labelFrame = 0;
    let groups, extentKey, drag = null, suppressClick = false;
    let zoom = 1, x = 0, y = 0;
    let fullscreenFallback = false;

    function mapExtent() {
      return maps[controls.extent.value];
    }

    function setViewport(nextZoom, nextX, nextY) {
      const height = mapExtent().height;
      zoom = Math.max(1, Math.min(maxZoom, nextZoom));
      const width = 800 / zoom;
      const visibleHeight = height / zoom;
      x = Math.max(0, Math.min(800 - width, nextX));
      y = Math.max(0, Math.min(height - visibleHeight, nextY));
      svg.setAttribute('viewBox', `${x} ${y} ${width} ${visibleHeight}`);
      actions.in.disabled = zoom >= maxZoom;
      actions.out.disabled = zoom <= 1;
      actions.reset.disabled = zoom === 1;
      scheduleLabels();
    }

    function scheduleLabels() {
      if (!labelFrame) labelFrame = requestAnimationFrame(layoutLabels);
    }

    function layoutLabels() {
      labelFrame = 0;
      const matrix = svg.getScreenCTM();
      if (!matrix) return;
      const scale = Math.abs(matrix.a);
      if (!scale || !Number.isFinite(scale)) return;
      const size = 12;
      const unit = 1 / scale;
      svg.style.setProperty('--map-marker-scale', unit);
      const occupied = [];
      const right = x + 800 / zoom;
      const bottom = y + mapExtent().height / zoom;
      for (const {node, kind, cx, cy, text, left, priority} of mapLabels) {
        const sx = (cx - x) * scale;
        const sy = (cy - y) * scale;
        const width = text.length * 8 + 12;
        const bounds = [sx + (left ? -width : 0), sy - size - 6, sx + (left ? 0 : width), sy + 5];
        const fits = cx >= x && cx <= right && cy >= y && cy <= bottom
          && bounds[0] >= 0 && bounds[2] <= (right - x) * scale
          && bounds[1] >= 0 && bounds[3] <= (bottom - y) * scale;
        const overlaps = occupied.some(b => bounds[0] < b[2] && bounds[2] > b[0]
          && bounds[1] < b[3] && bounds[3] > b[1]);
        const visible = labelOptions[kind].checked && fits && (priority || !overlaps);
        node.style.display = visible ? '' : 'none';
        if (visible) occupied.push(bounds);
      }
    }

    function zoomAt(factor, anchor = [x + 400 / zoom, y + mapExtent().height / (2 * zoom)]) {
      const next = Math.max(1, Math.min(maxZoom, zoom * factor));
      const ratio = zoom / next;
      setViewport(next, anchor[0] - (anchor[0] - x) * ratio, anchor[1] - (anchor[1] - y) * ratio);
    }

    function mapPoint(clientX, clientY) {
      const matrix = svg.getScreenCTM();
      if (!matrix) return null;
      return new DOMPoint(clientX, clientY).matrixTransform(matrix.inverse());
    }

    actions.in.onclick = () => zoomAt(1.5);
    actions.out.onclick = () => zoomAt(1 / 1.5);
    actions.reset.onclick = () => setViewport(1, 0, 0);
    svg.addEventListener('wheel', event => {
      if (!event.ctrlKey && !event.metaKey) return;
      const point = mapPoint(event.clientX, event.clientY);
      if (!point) return;
      event.preventDefault();
      zoomAt(Math.exp(-event.deltaY * .006), [point.x, point.y]);
    }, {passive:false});
    svg.addEventListener('keydown', event => {
      const offsets = {ArrowLeft:[-1,0], ArrowRight:[1,0], ArrowUp:[0,-1], ArrowDown:[0,1]};
      if (offsets[event.key]) {
        const [dx,dy] = offsets[event.key];
        setViewport(zoom, x + dx * 50 / zoom, y + dy * 50 / zoom);
      } else if (event.key === '+' || event.key === '=') zoomAt(1.5);
      else if (event.key === '-') zoomAt(1 / 1.5);
      else if (event.key === '0') setViewport(1, 0, 0);
      else return;
      event.preventDefault();
    });

    function gesture() {
      const [a,b] = pointers.values();
      return b ? {x:(a.x+b.x)/2, y:(a.y+b.y)/2, span:Math.hypot(a.x-b.x,a.y-b.y)}
        : {...a, span:0};
    }

    svg.addEventListener('pointerdown', event => {
      if (event.button !== 0 || pointers.size >= 2) return;
      if (!pointers.size) suppressClick = false;
      pointers.set(event.pointerId, {x:event.clientX, y:event.clientY});
      drag = gesture();
      if (pointers.size === 2) suppressClick = true;
    });
    svg.addEventListener('pointermove', event => {
      if (!pointers.has(event.pointerId)) return;
      pointers.set(event.pointerId, {x:event.clientX, y:event.clientY});
      const current = gesture();
      if (!suppressClick && Math.hypot(current.x-drag.x, current.y-drag.y) < 5) return;
      const previous = mapPoint(drag.x, drag.y);
      const next = mapPoint(current.x, current.y);
      if (!previous || !next) return;
      suppressClick = true;
      svg.classList.add('is-panning');
      for (const id of pointers.keys()) {
        if (!svg.hasPointerCapture(id)) svg.setPointerCapture(id);
      }
      if (drag.span > 0 && current.span > 0) zoomAt(current.span / drag.span, [previous.x, previous.y]);
      const moved = mapPoint(current.x, current.y);
      if (moved) setViewport(zoom, x + previous.x - moved.x, y + previous.y - moved.y);
      drag = current;
    });
    function endPointer(event) {
      if (!pointers.delete(event.pointerId)) return;
      drag = pointers.size ? gesture() : null;
      if (!drag) svg.classList.remove('is-panning');
    }
    for (const name of ['pointerup','pointercancel','lostpointercapture','pointerleave']) {
      svg.addEventListener(name, event => {
        if (name === 'lostpointercapture' && event.target !== svg) return;
        if (name !== 'pointerleave' || !svg.hasPointerCapture(event.pointerId)) endPointer(event);
      });
    }

    function fullscreenState() {
      const active = fullscreenFallback || document.fullscreenElement === workspace;
      actions.fullscreen.textContent = active ? 'Exit full screen' : 'Full screen';
      actions.fullscreen.setAttribute('aria-pressed', String(active));
    }

    function setFullscreenFallback(active) {
      fullscreenFallback = active;
      workspace.classList.toggle('map-expanded', active);
      document.documentElement.classList.toggle('network-map-expanded', active);
      fullscreenState();
      if (!active) actions.fullscreen.focus();
    }

    actions.fullscreen.onclick = async () => {
      if (fullscreenFallback) setFullscreenFallback(false);
      else if (document.fullscreenElement === workspace) await document.exitFullscreen();
      else {
        try {
          if (!workspace.requestFullscreen) throw Error('Fullscreen unavailable');
          await workspace.requestFullscreen();
        } catch {
          setFullscreenFallback(true);
        }
      }
    };
    workspace.addEventListener('fullscreenchange', fullscreenState);
    labelObserver = new ResizeObserver(scheduleLabels);
    labelObserver.observe(svg);
    for (const input of Object.values(labelOptions)) input.addEventListener('change', scheduleLabels);
    workspace.addEventListener('keydown', event => {
      if (event.key === 'Escape' && fullscreenFallback) setFullscreenFallback(false);
    });
    fullscreenState();


    function paint() {
      const extent = maps[controls.extent.value];
      const selected = inspect.value;
      const clipId = 'network-map-clip';
      if (extentKey !== controls.extent.value) {
        extentKey = controls.extent.value;
        setViewport(1, 0, 0);
      }
      const mode = colorMode.value;
      const colors = new Map();
      const frequencyLabels = [];
      mapLabels = [];
      svg.replaceChildren();
      const clip = element(svg, 'clipPath', {id:clipId});
      element(clip, 'rect', {width:800, height:extent.height});
      const layer = element(svg, 'g', {'clip-path':'url(#' + clipId + ')'});
      extent.paths.forEach((path, i) => element(layer, 'path', {d:path, class:i === 0 ? 'map-land' : 'map-boundary'}));
      const points = new Map();
      let unmapped = 0;
      for (const [key, route] of groups) {
        const {from, destination, count, mix} = route;
        const start = data.stations[from]?.point;
        const end = data.stations[destination]?.point;
        if (!start || !end) { unmapped++; continue; }
        const a = project(start, extent);
        const b = project(end, extent);
        const style = mix.has('mainline') || mix.has('other') ? 'solid' : mix.has('regional') ? 'regional' : 'corvus';
        const [color, label] = routeColor(route, mode);
        colors.set(label, color);
        const onMap = (x, y) => x >= 0 && x <= 800 && y >= 0 && y <= extent.height;
        for (const [code, point] of [[from,a],[destination,b]]) {
          if (onMap(...point)) points.set(code, point);
        }
        // Use the shorter longitude span and draw the wrapped copy when an
        // arc crosses the map seam.
        const period = 800 * 360 / extent.span;
        const wrap = Math.abs(b[0] - a[0]) > period / 2 ? Math.sign(a[0] - b[0]) * period : 0;
        const endX = b[0] + wrap;
        const bend = Math.min(36, Math.hypot(endX-a[0], b[1]-a[1]) * .11);
        for (const offset of wrap ? [0,-wrap] : [0]) {
          const controlX = (a[0]+endX)/2 + Math.sign(b[1]-a[1])*bend + offset;
          const controlY = (a[1]+b[1])/2 - Math.sign(endX-a[0])*bend;
          const arc = element(layer, 'path', {
            d:`M${a[0]+offset},${a[1]} Q${controlX},${controlY} ${endX+offset},${b[1]}`,
            class:`map-route map-${style}`, 'data-tone':color, 'stroke-width':.7+Math.sqrt(count)*.7,
            opacity:selected ? selected === key ? 1 : .12 : .52,
          });
          const cx = (a[0] + endX + 2 * offset + 2 * controlX) / 4;
          const cy = (a[1] + b[1] + 2 * controlY) / 4;
          if (onMap(cx, cy) && (!selected || selected === key)) frequencyLabels.push([cx, cy, count, selected === key]);
          arc.addEventListener('click', () => {
            if (!suppressClick) { inspect.value = key; showRouteSchedule(); }
          });
        }
      }
      const labeled = new Set([...selected.split('|'), controls.from.value, controls.to.value]);
      function markerAt(cx, cy) {
        const marker = element(layer, 'g', {transform:`translate(${cx},${cy})`});
        return element(marker, 'g', {class:'map-marker'});
      }
      function addLabel(parent, kind, cx, cy, text, priority) {
        const left = cx > 740;
        const node = element(parent, 'text', {x:left?-7:7, y:-5, style:'display:none',
          'text-anchor':left?'end':'start', class:`map-airport-label map-label-${kind}`});
        node.textContent = text;
        mapLabels.push({node, kind, cx, cy, text, left, priority});
      }
      for (const [code, [cx, cy]] of points) {
        const content = markerAt(cx, cy);
        const priority = labeled.has(code);
        element(content, 'circle', {r:priority ? 4 : 2.5,class:'map-airport'});
        addLabel(content, 'airport', cx, cy, code, priority);
      }
      for (const [cx, cy, count, priority] of frequencyLabels) {
        addLabel(markerAt(cx, cy), 'frequency', cx, cy, String(count), priority);
      }
      mapLabels.sort((a,b) => Number(b.priority) - Number(a.priority));
      scheduleLabels();
      const routes = [...groups.values()];
      const total = routes.reduce((sum,route) => sum + route.count, 0);
      const stations = new Set(routes.flatMap(route => [route.from, route.destination])).size;
      status.textContent = `${plural(groups.size, 'route')} · ${plural(stations, 'airport')} · ${plural(total, 'timetable departure')}`
        + (unmapped ? ` · ${unmapped} routes lack map coordinates` : '');
      legend.replaceChildren();
      for (const [label, color] of [...colors].sort(([a],[b]) => a.localeCompare(b))) {
        const item = document.createElement('span');
        item.className = 'map-key';
        const swatch = document.createElement('span');
        swatch.className = 'map-swatch';
        swatch.dataset.tone = color;
        item.append(swatch, label);
        legend.append(item);
      }
      if (colors.size) {
        const patterns = document.createElement('span');
        patterns.textContent = 'Width shows frequency · dashed regional · dotted Part 135';
        legend.append(patterns);
      }
      const route = groups.get(selected);
      detail.replaceChildren();
      if (route) {
        for (const [origin, operators] of [...route.directions].sort(([a],[b]) => a.localeCompare(b))) {
          const destination = origin === route.from ? route.destination : route.from;
          const line = document.createElement('span');
          line.textContent = stationLabel(origin) + ' → ' + stationLabel(destination) + ' · '
            + plural([...operators.values()].reduce((sum,count) => sum + count, 0), 'departure') + ' · '
            + [...operators].map(([code,count]) => code + ' ' + count).join(', ')
            + (route.codeshares.has(origin) ? ' · ' + [...route.codeshares.get(origin)].join(', ') : '');
          detail.append(line);
        }
      }
    }

    function applyFilters() {
      const filters = Object.fromEntries(Object.entries(controls).map(([key, select]) => [key, select.value]));
      const {matches, available} = matchingDepartures(departures, filters, facetKeys);
      for (const key of facetKeys) {
        const [, prompt, label = value => value] = facets[key];
        const options = [...available[key]].sort((a,b) => key === 'eqp'
          ? Number(b.startsWith('family:')) - Number(a.startsWith('family:')) || a.localeCompare(b)
          : a.localeCompare(b));
        optionList(controls[key], options.map(value => [value, label(value)]), prompt);
        controls[key].value = filters[key];
      }
      groups = routeGroups(matches);
      const previous = inspect.value;
      optionList(inspect, [...groups].sort(([a],[b]) => a.localeCompare(b))
        .map(([key,{from,destination,count,directions}]) => {
          const origin = directions.size === 1 ? directions.keys().next().value : from;
          const end = origin === from ? destination : from;
          return [key, `${origin} ${directions.size === 2 ? '↔' : '→'} ${end} · ${count}`];
        }), 'All matching routes');
      if (groups.has(previous)) inspect.value = previous;
      paint();
    }

    function ensureVisible(codes) {
      if (codes.some(code => {
        const point = data.stations[code]?.point;
        if (!point) return false;
        const [x,y] = project(point,maps.east);
        return x<0 || x>800 || y<0 || y>maps.east.height;
      })) controls.extent.value = 'world';
    }

    for (const [key, select] of Object.entries(controls)) {
      select.addEventListener('change', () => {
        if (key === 'from' || key === 'to') {
          ensureVisible([select.value]);
        }
        applyFilters();
      });
    }
    colorMode.addEventListener('change', paint);
    async function showRouteSchedule() {
      const airports = inspect.value.split('|');
      ensureVisible(airports);
      paint();
      if (airports.length !== 2) return;
      if (fullscreenFallback) setFullscreenFallback(false);
      else if (document.fullscreenElement === workspace) await document.exitFullscreen();
      openNetworkRoute(...airports);
    }
    inspect.addEventListener('change', showRouteSchedule);
    applyFilters();
  }

  window.openNetworkMap = async root => {
    const revision = ++loadRevision;
    labelObserver?.disconnect();
    root.textContent = 'Loading route map…';
    try {
      const [data, maps] = await Promise.all(['/network/map', '/static/network-map-basemap.json'].map(async url => {
        const response = await fetch(url);
        if (!response.ok) throw new Error('Route map unavailable');
        return response.json();
      }));
      if (revision === loadRevision) renderMap(root, data, maps);
    } catch {
      if (revision !== loadRevision) return;
      const retry = document.createElement('button');
      retry.type = 'button';
      retry.textContent = 'Retry route map';
      retry.onclick = () => window.openNetworkMap(root);
      root.replaceChildren('Route map unavailable. ', retry);
    }
  };
})();

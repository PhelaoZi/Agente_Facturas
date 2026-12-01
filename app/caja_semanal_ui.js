(() => {
  const panel = document.getElementById('caja-contenido');
  const estado = document.getElementById('caja-estado');
  const niveles = { revisar: 'Por revisar', alta: 'Alta', media: 'Media', baja: 'Baja' };
  let modelo;
  let activa = 0;
  let version = 0;

  function saldoBanco({ saldo, hoy }) {
    const detalle = saldo ? `${esc(saldo.fuente)} · ${fmtFecha(saldo.fecha)}` : 'Sin saldo registrado';
    return `<div class="caja-banco">
      <div><span>Saldo disponible en Itaú</span><strong>${clp(saldo?.monto)}</strong>
        <span class="caja-ayuda">${detalle}</span></div>
      <details><summary>Confirmar saldo de la cuenta</summary>
        <form data-accion="guardar_saldo_caja" class="caja-controles">
          <label class="caja-control-label">Saldo real (CLP)
            <input name="monto" type="number" step="1" value="${saldo?.monto ?? ''}" required></label>
          <label class="caja-control-label">Fecha observada
            <input name="fecha" type="date" value="${hoy}" max="${hoy}" required></label>
          <button type="submit">Guardar saldo</button>
        </form>
      </details>
    </div>`;
  }

  function tarjeta(s, i) {
    const activaAhora = i === activa;
    return `<article class="caja-semana">
      <h3>${i === 0 ? 'Esta semana' : 'Próxima semana'}</h3>
      <div class="caja-ayuda">${fmtFecha(s.inicio)} al ${fmtFecha(s.fin)}</div>
      <span class="caja-cierre ${s.saldo_final < 0 ? 'neg' : ''}">${clp(s.saldo_final)}</span>
      <span>Cierre contando solo lo que marcaste</span>
      <p class="caja-esperado">Si los clientes pagan como siempre:
        <strong class="${s.cierre_esperado < 0 ? 'neg' : 'pos'}">${clp(s.cierre_esperado)}</strong></p>
      <dl>
        <div><dt>Saldo inicial</dt><dd>${clp(s.saldo_inicial)}</dd></div>
        <div><dt>Cobros de probabilidad alta</dt><dd class="pos">${clp(s.ingresos)}</dd></div>
        <div><dt>Cobros esperados · según historial</dt><dd class="pos">${clp(s.esperado)}</dd></div>
        <div><dt>Pagos previstos</dt><dd class="neg">${clp(s.egresos)}</dd></div>
        <div><dt>Cierre sin estos cobros ni los de la semana anterior</dt><dd>${clp(s.saldo_sin_cobros)}</dd></div>
        <div><dt>Cobros posibles · media</dt><dd>${clp(s.posibles)}</dd></div>
      </dl>
      <button type="button" data-caja-semana="${i}" aria-pressed="${activaAhora}">Ver ${i === 0 ? 'esta' : 'próxima'} semana</button>
    </article>`;
  }

  function formularioFactura(f, s) {
    const elegida = modelo.semanas.find(x => x.inicio === f.semana) ?? s;
    const anteriores = f.plan_anterior ? '<small class="caja-nota">Revisar plan anterior</small>' : '';
    return `<form class="caja-controles" data-accion="guardar_plan_cobro">
      <input name="folio" type="hidden" value="${f.folio}">
      <label class="caja-control-label">Probabilidad
        <select name="nivel" aria-label="Probabilidad folio ${f.folio}">${Object.entries(niveles).map(([clave, texto]) =>
          `<option value="${clave}" ${clave === f.nivel ? 'selected' : ''}>${texto}</option>`).join('')}</select>
      </label>
      <label class="caja-control-label">Semana
        <select name="semana">${modelo.semanas.map((x, i) => `<option value="${x.inicio}" ${x.inicio === elegida.inicio ? 'selected' : ''}>
          ${i === 0 ? 'Esta' : 'Próxima'} · ${fmtFecha(x.inicio).slice(0, 5)}</option>`).join('')}</select>
      </label>
      <label class="caja-control-label">Fecha opcional
        <input name="fecha_cobro" type="date" value="${f.fecha_cobro || ''}"
          min="${elegida.inicio > modelo.hoy ? elegida.inicio : modelo.hoy}" max="${elegida.fin}"></label>
      <button type="submit" aria-label="Guardar estimación folio ${f.folio}">Guardar</button>
      ${anteriores}
    </form>`;
  }

  function tablaFacturas(facturas, s) {
    if (!facturas.length) return '<p class="caja-ayuda">Sin facturas en este grupo.</p>';
    const filas = facturas.map(f => `<tr><td>${esc(f.cliente)}<br><small>Folio ${f.folio}</small></td>
      <td><span class="caja-plazo ${f.estado === 'vencida' ? 'neg' : 'caja-vence'}">${fmtFecha(f.vence)}</span></td>
      <td>${f.fecha_historial ? `${fmtFecha(f.fecha_historial)} · ${f.dias_historial} días` : 'Historial insuficiente'}</td>
      <td class="num">${clp(f.saldo)}</td><td>${formularioFactura(f, s)}</td></tr>`).join('');
    return `<div class="caja-tabla"><table><thead><tr><th>Factura</th><th>Vencimiento</th><th>Según historial</th>
      <th class="num">Por cobrar</th><th>Plan de cobro</th></tr></thead><tbody>${filas}</tbody></table></div>`;
  }

  function grupos(s) {
    const mostrar = (clave, titulo) => {
      const filas = s.facturas.filter(f => f.estado === clave);
      const total = filas.reduce((a, f) => a + Number(f.saldo), 0);
      return `<details class="caja-grupo" ${clave === 'posterior' ? '' : 'open'}>
        <summary><span class="caja-plazo ${clave === 'vencida' ? 'neg' : clave === 'vence' ? 'caja-vence' : ''}">
          ${titulo}</span> · ${filas.length} · ${clp(total)}</summary>
        ${tablaFacturas(filas, s)}</details>`;
    };
    return mostrar('vencida', 'Vencidas antes de esta semana') +
      mostrar('vence', 'Cumplen 30 días esta semana') + mostrar('posterior', 'Vencen más adelante');
  }

  function detalleDiario(s) {
    const filas = s.dias.map(d => {
      const pagos = d.pagos.map(g => `${esc(g.descripcion)} ${clp(g.monto)}`);
      const cobros = d.cobros.map(f => `${esc(f.cliente)} · ${f.folio} ${clp(f.saldo)}`);
      return `<tr><th scope="row">${fmtFecha(d.fecha)}</th><td>${pagos.join('<br>') || '—'}</td>
        <td class="num">${clp(d.egresos)}</td><td>${cobros.join('<br>') || '—'}</td>
        <td class="num">${clp(d.ingresos)}</td><td class="num ${d.saldo < 0 ? 'neg' : ''}">${clp(d.saldo)}</td></tr>`;
    }).join('');
    return `<details><summary>Ver movimientos por día</summary><div class="caja-tabla">
      <table><thead><tr><th>Fecha</th><th>Qué pagar</th><th class="num">Pagos</th><th>Qué cobrar</th>
      <th class="num">Cobros alta</th><th class="num">Saldo</th></tr></thead><tbody>${filas}</tbody></table>
      </div></details>`;
  }

  function filaPorRevisar(p) {
    return `<tr>
      <td>${esc(p.descripcion)}<br><small class="caja-ayuda">${esc(p.proveedor || 'sin proveedor')}
        · vencía ${fmtFecha(p.fecha)}${p.recurrente ? ' · mensual' : ''}</small></td>
      <td class="num">${clp(p.monto)}</td>
      <td><div class="caja-acciones">
        <form class="caja-controles" data-accion="editar_gasto">
          <input name="id" type="hidden" value="${Number(p.id)}">
          <label class="caja-control-label">Nuevo vencimiento
            <input name="fecha" type="date" value="${modelo.hoy}" required></label>
          <button type="submit">Reprogramar</button>
        </form>
        <form class="caja-controles" data-accion="marcar_gasto_pagado">
          <input name="id" type="hidden" value="${Number(p.id)}">
          <button type="submit">Ya lo pagué</button>
        </form>
        <form class="caja-controles" data-accion="borrar_gasto" data-confirmar="borrar">
          <input name="id" type="hidden" value="${Number(p.id)}">
          <button type="submit">Ya no corre</button>
        </form>
      </div></td></tr>`;
  }

  function pagosPorRevisar(pagos) {
    if (!pagos.length) return '';
    const total = pagos.reduce((a, p) => a + Number(p.monto), 0);
    return `<details><summary>Gastos antiguos por revisar · ${clp(total)}</summary>
      <p class="caja-ayuda">Vencieron hace más de 60 días y <strong>no entran en la proyección</strong>:
        nadie los marcó pagados, así que no se sabe si siguen vivos. Reprograma los que siguen
        corriendo —vuelven al cierre— y saca los que ya no.</p>
      <div class="caja-tabla"><table><thead><tr><th>Gasto</th><th class="num">Monto</th>
        <th>Qué hago con él</th></tr></thead>
        <tbody>${pagos.map(filaPorRevisar).join('')}</tbody></table></div></details>`;
  }

  function dibujar() {
    const s = modelo.semanas[activa];
    panel.className = 'caja-panel';
    panel.innerHTML = `${saldoBanco(modelo)}
      <div class="caja-semanas">${modelo.semanas.map(tarjeta).join('')}</div>
      ${detalleDiario(s)}${pagosPorRevisar(modelo.pagos_por_revisar)}
      <h3>Facturas por cobrar · ${fmtFecha(s.inicio)} al ${fmtFecha(s.fin)}</h3>
      <p class="caja-ayuda">Alta suma al cierre. Si dejas la fecha vacía, se cuenta el último día de la semana.</p>
      ${grupos(s)}`;
  }

  async function cargar() {
    const consulta = ++version;
    if (!modelo) panel.textContent = 'Cargando caja…';
    try {
      const res = await fetch('/api/caja-semanal', { cache: 'no-store' });
      const datos = await res.json();
      if (!res.ok) throw new Error(datos.error || 'No se pudo consultar Caja.');
      if (consulta !== version) return;
      modelo = datos;
      dibujar();
    } catch (error) {
      if (consulta === version) estado.textContent = error.message;
      if (!modelo) panel.textContent = '';
    }
  }

  async function guardar(evento) {
    const forma = evento.target;
    if (!forma.matches('form[data-accion]')) return;
    evento.preventDefault();
    if (forma.dataset.confirmar) {
      // El texto sale del DOM, no de una plantilla: `esc` no escapa comillas y
      // la descripción del gasto la escribe el usuario.
      const que = forma.closest('tr')?.querySelector('td')?.textContent.trim() || 'este gasto';
      if (!confirm(`¿Sacar de las cuentas por pagar?\n\n${que}`)) return;
    }
    const botones = [...panel.querySelectorAll('form button')];
    if (botones.some(b => b.disabled)) return;
    botones.forEach(b => { b.disabled = true; });
    estado.textContent = 'Guardando…';
    try {
      const res = await fetch('/api/ejecutar-accion', {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ tipo_accion: forma.dataset.accion,
          params: Object.fromEntries(new FormData(forma)) }),
      });
      const datos = await res.json();
      if (!res.ok || !datos.ok) throw new Error(datos.error || 'No se pudo guardar.');
      estado.textContent = datos.mensaje;
      await cargar();
    } catch (error) {
      estado.textContent = error.message;
    } finally {
      botones.forEach(b => { b.disabled = false; });
    }
  }

  function cambiarSemana(evento) {
    if (evento.target.name !== 'semana') return;
    const semana = modelo.semanas.find(x => x.inicio === evento.target.value);
    const fecha = evento.target.form.elements.fecha_cobro;
    fecha.min = semana.inicio > modelo.hoy ? semana.inicio : modelo.hoy;
    fecha.max = semana.fin;
    if (fecha.value < fecha.min || fecha.value > fecha.max) fecha.value = '';
  }

  panel.addEventListener('submit', guardar);
  panel.addEventListener('change', cambiarSemana);
  panel.addEventListener('click', evento => {
    const boton = evento.target.closest('[data-caja-semana]');
    if (!boton) return;
    activa = Number(boton.dataset.cajaSemana);
    dibujar();
    panel.querySelector('[aria-pressed="true"]')?.focus();
  });
  window.cargarCajaSemanal = cargar;
  if (location.hash === '#caja') showSection('caja');
})();

(() => {
  'use strict';

  const api = '/api/cotizaciones';
  const ver = id => document.getElementById(id);
  const form = ver('cot-filtros');
  const formato = new Intl.NumberFormat('es-CL', {maximumFractionDigits: 4});
  const numero = valor => valor == null ? '—' : formato.format(valor);
  const dinero = (valor, moneda = 'CLP') => valor == null ? '—'
    : (moneda === 'CLP' ? '$' : esc(moneda) + ' ') + numero(valor);
  const fecha = valor => valor ? valor.split('-').reverse().join('/') : '—';
  const fechaMostrada = cot => cot.fecha_emision ? fecha(cot.fecha_emision)
    : fecha(cot.fecha_recepcion) + ' <span class="cot-aviso">· recibida</span>';
  const vigencia = cot => cot.fecha_vencimiento ? fecha(cot.fecha_vencimiento)
    : cot.vigencia_texto ? esc(cot.vigencia_texto) : '—';
  let pagina = 1;
  let pedidoListado = 0;
  let pedidoDetalle = 0;
  let previa = null;

  async function pedir(url, opciones) {
    const respuesta = await fetch(url, opciones);
    const datos = await respuesta.json();
    if (!respuesta.ok) throw new Error(datos.error || 'La operación no está disponible.');
    return datos;
  }

  function boton(cot, texto) {
    return '<button class="cot-enlace" type="button" data-cot="' + Number(cot.id)
      + '">' + esc(texto) + '</button>';
  }

  function tabla(cabeceras, filas) {
    return '<table><thead><tr>' + cabeceras.map(c => '<th scope="col">' + c + '</th>').join('')
      + '</tr></thead><tbody>' + filas.map(f => '<tr>' + f.map(c => '<td>' + c + '</td>').join('')
      + '</tr>').join('') + '</tbody></table>';
  }

  function unitario(linea, moneda) {
    const original = dinero(linea.precio_original, linea.moneda_original);
    const pesos = dinero(linea.precio_unitario, moneda);
    const porKg = linea.peso_presentacion_kg > 0 && linea.precio_unitario != null
      ? '<br><span class="cot-aviso">' + dinero(linea.precio_unitario / linea.peso_presentacion_kg, moneda) + '/kg</span>' : '';
    return linea.precio_original == null ? pesos + porKg
      : original + (linea.precio_unitario == null ? '' : '<br>' + pesos);
  }

  function productos(cot) {
    if (!cot.lineas.length) return '<p>Detalle de productos pendiente.</p>';
    const filas = cot.lineas.map(l => [
      esc(l.descripcion) + (l.sku ? '<br><span class="cot-aviso">' + esc(l.sku) + '</span>' : ''),
      numero(l.cantidad) + ' ' + esc(l.unidad) + (l.alternativa ? ' · alternativa' : ''),
      unitario(l, cot.moneda),
      l.descuento == null ? '—' : l.descuento_tipo === '%' ? numero(l.descuento) + '%' : dinero(l.descuento, cot.moneda),
      dinero(l.importe, cot.moneda),
    ]);
    return '<div class="cot-tabla">' + tabla(['Producto', 'Cantidad', 'Precio unitario', 'Descuento', 'Importe'], filas) + '</div>';
  }

  async function cargar(nuevaPagina = pagina) {
    const actual = ++pedidoListado;
    const filtros = new URLSearchParams(new FormData(form));
    filtros.set('pagina', String(nuevaPagina));
    const estado = ver('cot-estado');
    estado.textContent = 'Cargando cotizaciones…';
    try {
      const datos = await pedir(api + '?' + filtros);
      if (actual !== pedidoListado) return;
      pagina = datos.pagina;
      pintarListado(datos, filtros.get('q').trim());
      estado.textContent = datos.cotizaciones.length ? '' : 'No hay cotizaciones para este período o búsqueda.';
    } catch (error) {
      if (actual !== pedidoListado) return;
      ver('cot-listado').replaceChildren();
      ver('cot-paginacion').hidden = true;
      estado.textContent = error.message;
    }
  }

  function pintarListado(datos, consulta) {
    const cabeceras = ['Emisión / recepción', 'Proveedor', 'Folio', 'Vigencia', 'Total'];
    if (consulta) cabeceras.splice(4, 0, 'Productos encontrados');
    const filas = datos.cotizaciones.map(cot => {
      const fila = [fechaMostrada(cot), esc(cot.proveedor), boton(cot, cot.folio), vigencia(cot),
        dinero(cot.total, cot.moneda) + (cot.detalle_pendiente ? '<br><span class="cot-aviso">Detalle pendiente</span>' : '')];
      if (consulta) fila.splice(4, 0, (cot.coincidencias || []).map(c =>
        '<div>' + esc(c.descripcion) + ' · ' + unitario(c, cot.moneda) + '</div>').join('') || '—');
      return fila;
    });
    ver('cot-listado').innerHTML = filas.length ? tabla(cabeceras, filas) : '';
    ver('cot-paginacion').hidden = pagina === 1 && !datos.hay_mas;
    ver('cot-pagina').textContent = 'Página ' + pagina;
    ver('cot-anterior').disabled = pagina === 1;
    ver('cot-siguiente').disabled = !datos.hay_mas;
  }

  function resumen(cot) {
    return '<h3>' + esc(cot.proveedor) + ' · ' + esc(cot.folio) + '</h3>'
      + '<p>' + fechaMostrada(cot) + ' · Vigencia ' + vigencia(cot) + '</p>'
      + '<p>Neto ' + dinero(cot.neto, cot.moneda) + ' · IVA ' + dinero(cot.iva, cot.moneda)
      + ' · <strong>Total ' + dinero(cot.total, cot.moneda) + '</strong></p>'
      + (cot.detalle_pendiente ? '<p class="cot-aviso">Hay datos de esta cotización pendientes de verificar.</p>' : '')
      + productos(cot);
  }

  function fuentes(cot) {
    const originales = cot.fuentes.map(f => {
      const enlace = f.tiene_pdf ? api + '/fuentes/' + Number(f.id) + '/pdf'
        : 'https://mail.google.com/mail/#all/' + encodeURIComponent(f.gmail_id);
      return '<li><a target="_blank" rel="noopener noreferrer" href="' + enlace + '">' + esc(f.titulo)
        + '</a>' + (f.fecha_recepcion ? ' · recibida el ' + fecha(f.fecha_recepcion) : '')
        + (f.vencimiento_informado ? ' · vencimiento informado por correo ' + fecha(f.vencimiento_informado) : '')
        + '</li>';
    });
    return '<h3>Documentos y correos</h3><ul>' + originales.join('') + '</ul>';
  }

  function versiones(cot) {
    if (!cot.versiones.length) return '';
    return '<h3>Otras versiones del folio</h3><ul>' + cot.versiones.map(v => '<li>'
      + boton(v, fecha(v.fecha_emision || v.fecha_recepcion)) + ' · ' + dinero(v.total, cot.moneda) + '</li>').join('') + '</ul>';
  }

  async function abrir(id) {
    const actual = ++pedidoDetalle;
    const panel = ver('cot-detalle');
    panel.hidden = false;
    panel.textContent = 'Cargando detalle…';
    try {
      const cot = await pedir(api + '/' + Number(id));
      if (actual !== pedidoDetalle) return;
      panel.innerHTML = resumen(cot) + fuentes(cot) + versiones(cot);
      panel.scrollIntoView({block: 'nearest'});
    } catch (error) {
      if (actual === pedidoDetalle) panel.textContent = error.message;
    }
  }

  function limpiarPrevia() {
    previa = null;
    ver('cot-previa').replaceChildren();
    ver('cot-confirmar').hidden = true;
    ver('cot-estado-importar').textContent = '';
  }

  async function mostrarResultadoImportacion(datos, confirmar, archivo) {
    const estado = ver('cot-estado-importar');
    if (confirmar) {
      ver('cot-pdf').value = '';
      limpiarPrevia();
      estado.textContent = datos.fuente_guardada ? 'Cotización guardada.' : 'Este PDF ya estaba guardado.';
      await cargar();
      await abrir(datos.id);
    } else {
      previa = {archivo, sha256: datos.sha256};
      ver('cot-previa').innerHTML = resumen({...datos.cotizacion, detalle_pendiente: datos.detalle_pendiente});
      ver('cot-confirmar').hidden = false;
      estado.textContent = '';
    }
  }

  async function importar(confirmar) {
    const entrada = ver('cot-pdf');
    const archivo = entrada.files[0];
    const estado = ver('cot-estado-importar');
    if (!archivo) {
      estado.textContent = 'Selecciona un PDF.';
      return;
    }
    if (confirmar && previa?.archivo !== archivo) return;
    const opciones = new URLSearchParams({nombre: archivo.name});
    if (confirmar) opciones.set('confirmar', previa.sha256);
    else limpiarPrevia();
    const botones = ['cot-revisar', 'cot-confirmar'].map(ver);
    [entrada, ...botones].forEach(control => { control.disabled = true; });
    estado.textContent = confirmar ? 'Guardando cotización…' : 'Leyendo PDF…';
    try {
      const datos = await pedir(api + '/importar?' + opciones, {
        method: 'POST', headers: {'Content-Type': 'application/pdf'}, body: archivo,
      });
      await mostrarResultadoImportacion(datos, confirmar, archivo);
    } catch (error) {
      estado.textContent = error.message;
    } finally {
      [entrada, ...botones].forEach(control => { control.disabled = false; });
    }
  }

  form.addEventListener('submit', evento => {
    evento.preventDefault();
    cargar(1);
  });
  form.addEventListener('reset', () => setTimeout(() => cargar(1)));
  ver('cot-anterior').addEventListener('click', () => cargar(pagina - 1));
  ver('cot-siguiente').addEventListener('click', () => cargar(pagina + 1));
  ver('sec-cotizaciones').addEventListener('click', evento => {
    const version = evento.target.closest('[data-cot]')?.dataset.cot;
    if (version) abrir(version);
  });
  ver('cot-pdf').addEventListener('change', limpiarPrevia);
  ver('cot-revisar').addEventListener('click', () => importar(false));
  ver('cot-confirmar').addEventListener('click', () => importar(true));
  window.cargarCotizaciones = () => cargar();
})();

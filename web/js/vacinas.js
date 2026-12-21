/**
 * Motor determinístico offline do Calendário Nacional de Vacinação PNI/MS 2026 + .ics Zero-PII.
 * Paridade com src/saude_br/vacinas/engine.py.
 */

import { assertZeroPii } from "./core.js";

function addMonths(year, month, offset) {
  const total = year * 12 + (month - 1) + offset;
  return [Math.floor(total / 12), (total % 12) + 1];
}

function escapeIcs(value) {
  return String(value ?? "")
    .replace(/\\/g, "\\\\")
    .replace(/;/g, "\\;")
    .replace(/,/g, "\\,")
    .replace(/\r?\n/g, " ");
}

function fnv1aHex(str) {
  let hash = 0x811c9dc5;
  for (let i = 0; i < str.length; i += 1) {
    hash ^= str.charCodeAt(i);
    hash = Math.imul(hash, 0x01000193);
  }
  return (hash >>> 0).toString(16).padStart(8, "0");
}

export function buildZeroPiiIcs(grupo, vacinas, anoRef, mesRef) {
  const lines = [
    "BEGIN:VCALENDAR",
    "VERSION:2.0",
    "PRODID:-//vstiago//saude-br PNI 2026//PT-BR",
    "CALSCALE:GREGORIAN",
    "METHOD:PUBLISH",
  ];
  const mmRef = String(mesRef).padStart(2, "0");
  vacinas.forEach((vac, i) => {
    const offset = vac.mes_offset ?? 0;
    const [y, m] = addMonths(anoRef, mesRef, offset);
    const mm = String(m).padStart(2, "0");
    const dtStart = `${String(y).padStart(4, "0")}${mm}01`;
    const dtEnd = `${String(y).padStart(4, "0")}${mm}02`;
    const uid = fnv1aHex(`saude-br|pni2026|${grupo}|${i + 1}|${vac.vacina}|${anoRef}${mmRef}`);
    lines.push(
      "BEGIN:VEVENT",
      `UID:pni-${uid}@saude-br.invalid`,
      `DTSTAMP:${String(anoRef).padStart(4, "0")}${mmRef}01T090000Z`,
      `DTSTART;VALUE=DATE:${dtStart}`,
      `DTEND;VALUE=DATE:${dtEnd}`,
      `SUMMARY:${escapeIcs(`Conferir vacina PNI na UBS - ${vac.vacina}`)}`,
      `DESCRIPTION:${escapeIcs(`Lembrete informativo PNI/MS 2026 (${grupo}). Momento de rotina: ${vac.momento_rotina}. Confirme esquema individual na sala de vacinas da UBS. Sem dados pessoais.`)}`,
      "END:VEVENT",
    );
  });
  lines.push("END:VCALENDAR");
  return `${lines.join("\r\n")}\r\n`;
}

export function consultarCalendarioVacinalPni(rawInput, paramsBundle) {
  assertZeroPii(rawInput);
  const pni = paramsBundle?.calendario_pni;
  if (!pni) {
    throw new Error("Dados do Calendário PNI 2026 ausentes em params.json.");
  }
  const grupo = rawInput.grupo ?? "adulto";
  const gerarIcs = Boolean(rawInput.gerar_ics);
  const anoNum = Number(rawInput.ano_referencia ?? 2026);
  const mesNum = Number(rawInput.mes_referencia ?? 1);
  const anoRef = Math.min(2035, Math.max(2025, Number.isFinite(anoNum) ? anoNum : 2026));
  const mesRef = Math.min(12, Math.max(1, Number.isFinite(mesNum) ? mesNum : 1));
  const vacinas = pni.grupos?.[grupo] || [];
  const ics = gerarIcs ? buildZeroPiiIcs(grupo, vacinas, anoRef, mesRef) : null;

  return {
    edicao_pni: pni.meta.edicao,
    grupo,
    vacinas,
    total_vacinas: vacinas.length,
    ics_conteudo: ics,
    aviso_pni: pni.meta.aviso,
    resumo: `${vacinas.length} vacina(s)/esquema(s) oficial(is) do PNI/MS ${pni.meta.edicao} para '${grupo}'. Confirme sempre a caderneta na sala de vacinas da UBS.`,
    canais_emergencia: paramsBundle.canais_emergencia || [],
    aviso_legal: paramsBundle.aviso_legal || "",
  };
}

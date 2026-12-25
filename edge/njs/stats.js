// =============================================================================
// /stats endpoint for an edge (runs inside nginx via the njs module).
// It reads /var/log/nginx/cache.log, counts the "cache=XXX" field of every
// line and returns JSON like:
//   {"edge":"edge1","total":120,"HIT":100,"MISS":20,...,"hit_ratio":0.833}
// Reset the counters with: bash scripts/reset_edge_stats.sh
// =============================================================================

// Node.js-style file system module provided by njs.
import fs from 'fs';

// Path of the second access log defined in nginx.conf.
var LOG_FILE = '/var/log/nginx/cache.log';

function report(r) {
    // One counter per cache status nginx can report.
    var counts = {HIT: 0, MISS: 0, EXPIRED: 0, STALE: 0, UPDATING: 0,
                  REVALIDATED: 0, BYPASS: 0};
    var total = 0;
    var text = '';

    // The log may not exist yet (no requests so far) - that is fine.
    try {
        text = fs.readFileSync(LOG_FILE, 'utf8');
    } catch (e) {
        text = '';
    }

    // Count the cache status on every line.
    var lines = text.split('\n');
    for (var i = 0; i < lines.length; i++) {
        var m = lines[i].match(/ cache=([A-Z]+) /);
        if (m && counts.hasOwnProperty(m[1])) {
            counts[m[1]] += 1;
            total += 1;
        }
    }

    // Hit ratio = served from cache / all cacheable requests.
    var served_from_cache = counts.HIT + counts.STALE + counts.UPDATING + counts.REVALIDATED;
    var result = {
        edge: r.variables.hostname,
        total: total,
        hit_ratio: total > 0 ? Math.round((served_from_cache / total) * 1000) / 1000 : 0
    };
    for (var k in counts) {
        result[k] = counts[k];
    }

    // Return JSON. "no-store" so the stats themselves are never cached.
    r.headersOut['Content-Type'] = 'application/json';
    r.headersOut['Cache-Control'] = 'no-store';
    r.return(200, JSON.stringify(result) + '\n');
}

export default {report};

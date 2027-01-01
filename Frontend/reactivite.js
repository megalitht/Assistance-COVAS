/* =====================================================================
   COVAS — Réglages > Réactivité : graphique en flammes des temps de réaction.
   Mesures : Backend/module/chrono.py (data/temps_reaction.json), lues par l'application (app.py,
   temps_reaction) ou dans un fichier choisi à la main.

   Chaque action est représentée par une VRAIE exécution : celle dont le temps de réaction est médian
   (une moyenne des étapes mélangerait des déroulements différents). La largeur est le temps passé ;
   sous chaque bloc, les étapes qui le composent. Deux étapes en même temps (la touche et la voix)
   sont sur deux lignes.
   ===================================================================== */
(() => {
    'use strict';
    const $ = id => document.getElementById(id);
    const FAMILLES = {
        ecoute: 'Silence de fin de phrase', transcription: 'Whisper', comprehension: 'Compréhension',
        touche: 'Touches', jeu: 'Attente du jeu', voix: 'Voix du COVAS', attente: 'Files et pauses', commande: 'Commande (reste)',
    };
    const ORIGINES = { voix: 'voix', bouton: 'bouton', ecrit: 'écrit', jeu: 'jeu' };
    const NOMS = { pas_compris: 'Pas compris', mot_de_reveil: '« Covas » seul', fsd: 'FSD', NVG: 'Vision nocturne', hud: 'Mode HUD',
        train_atterrissage: 'Train d\'atterrissage', carte_galaxie: 'Carte de la galaxie', carte_systeme: 'Carte du système',
        energie_mtr: 'Énergie aux moteurs', energie_arm: 'Énergie aux armes', energie_sys: 'Énergie aux systèmes', reset: 'Équilibrer l\'énergie',
        vitesse_zero: 'Vitesse zéro', ShieldState: 'Boucliers' };
    const LARGEUR_NOM = 34;                        // px : en dessous, le bloc n'affiche pas son nom
    const EXECUTIONS_MAX = 12;
    let donnees = null, choisie = null, execution = null;

    // ----------------------------------------------------------------
    //  OUTILS
    // ----------------------------------------------------------------
    /** Texte toujours posé avec textContent : les phrases viennent du micro ou d'un fichier reçu. */
    function creer(balise, classe, texte) {
        const e = document.createElement(balise);
        if (classe) e.className = classe;
        if (texte !== undefined) e.textContent = texte;
        return e;
    }
    const virgule = (x, n) => x.toFixed(n).replace('.', ',');
    const temps = ms => ms === 0 ? '0' : ms >= 995 ? `${virgule(ms / 1000, 2)} s` : ms >= 10 ? `${Math.round(ms)} ms` : `${virgule(ms, 1)} ms`;
    const couleur = famille => `var(--f-${famille in FAMILLES ? famille : 'commande'})`;
    const pluriel = (n, mot) => `${n} ${mot}${n > 1 ? 's' : ''}`;

    function mediane(valeurs) {
        const t = [...valeurs].sort((a, b) => a - b), m = t.length >> 1;
        return t.length % 2 ? t[m] : (t[m - 1] + t[m]) / 2;
    }

    function nomAction(mesure) {
        let nom = mesure.action || '?';
        if (nom.startsWith('conversation:')) nom = 'conversation : ' + nom.slice(13);
        nom = NOMS[nom] || nom.replace(/_/g, ' ');
        if (mesure.genre === 'jeu') nom = nom.replace(/([a-z])([A-Z])/g, '$1 $2');
        return nom[0].toUpperCase() + nom.slice(1) + (mesure.genre === 'voix' ? '' : ` (${ORIGINES[mesure.genre] || mesure.genre})`);
    }

    // ----------------------------------------------------------------
    //  LECTURE
    // ----------------------------------------------------------------
    const nombre = x => typeof x === 'number' && Number.isFinite(x) && x >= 0;
    function valide(m) {
        return m && typeof m === 'object' && typeof m.action === 'string' && nombre(m.reaction) && nombre(m.duree) && Array.isArray(m.etapes)
            && m.etapes.every((e, i) => Array.isArray(e) && typeof e[0] === 'string' && nombre(e[3]) && nombre(e[4])
                && (e[2] === null || (Number.isInteger(e[2]) && e[2] >= 0 && e[2] < i)));
    }

    function recevoir(document_) {
        if (!Array.isArray(document_?.mesures)) throw new Error('ce fichier ne contient pas de temps de réaction');
        const mesures = document_.mesures.filter(valide);
        donnees = { mesures, derniere: mesures.at(-1)?.session };
        choisie = execution = null;
        rendre();
    }

    async function actualiser() {
        try {
            if (window.COVAS_TEMPS) { recevoir(window.COVAS_TEMPS); return; }
            const api = window.pywebview?.api || (window.parent !== window && window.parent.pywebview?.api);
            if (!api?.temps_reaction) {
                message('Les mesures se lisent dans l\'application COVAS. Ici, ouvre un fichier temps_reaction.json (dossier Backend/data du COVAS).');
                return;
            }
            recevoir(await api.temps_reaction());
        } catch (erreur) { message(`Mesures illisibles : ${erreur.message || erreur}`); }
    }

    function message(texte) {
        $('reac-vide').textContent = texte;
        $('reac-contenu').hidden = !!texte;
    }

    // ----------------------------------------------------------------
    //  CALCULS
    // ----------------------------------------------------------------
    /** Actions retenues par les filtres, la plus lente d'abord, avec leur exécution médiane. */
    function actions() {
        const session = $('reac-session').value, genre = $('reac-genre').value, groupes = new Map();
        for (const m of donnees.mesures) {
            if ((genre && m.genre !== genre) || (session === 'derniere' && m.session !== donnees.derniere)) continue;
            const cle = `${m.genre}|${m.action}`;
            if (!groupes.has(cle)) groupes.set(cle, { cle, nom: nomAction(m), mesures: [] });
            groupes.get(cle).mesures.push(m);
        }
        return [...groupes.values()].map(a => {
            const triees = [...a.mesures].sort((x, y) => x.reaction - y.reaction);
            return { ...a, mediane: mediane(triees.map(m => m.reaction)), max: triees.at(-1).reaction,
                typique: triees[(triees.length - 1) >> 1] };
        }).sort((a, b) => b.mediane - a.mediane);
    }

    /** Fin de ce qui est montré : la réplique dure quelques secondes mais ne retarde rien, d'où « commande ». */
    function limite(m) {
        const etendue = $('reac-etendue').value;
        const fins = etendue === 'reaction' ? [] : etendue === 'tout' ? [m.duree]
            : m.etapes.filter(e => e[0] !== 'Réplique').map(e => e[4]);
        return Math.max(1, m.reaction, ...fins);
    }

    /** Étapes d'une exécution -> blocs {nom, famille, debut, fin, ligne}, coupés à `fin`. Une étape va sous
        sa parente, ou plus bas si la place est déjà prise au même moment. */
    function blocs(mesure, fin) {
        const poses = new Array(mesure.etapes.length), lignes = [];
        mesure.etapes.map((e, i) => i).sort((a, b) => mesure.etapes[a][3] - mesure.etapes[b][3] || a - b).forEach(i => {
            const [nom, famille, parente, debut, finEtape] = mesure.etapes[i];
            if (debut >= fin) return;
            const bout = Math.min(finEtape, fin);
            let ligne = parente === null ? 0 : (poses[parente]?.ligne ?? -1) + 1;
            while ((lignes[ligne] || []).some(b => b.debut < bout - 0.05 && debut < b.fin - 0.05)) ligne++;
            poses[i] = { nom, famille, debut, fin: bout, ligne, entiere: finEtape - debut, coupee: finEtape > fin };
            (lignes[ligne] ||= []).push(poses[i]);
        });
        return poses.filter(Boolean);
    }

    /** Temps passé dans chaque famille : chaque instant compte une fois, pour l'étape la plus précise. */
    function parts(liste) {
        const total = {};
        for (const { mesure, fin } of liste) {
            const poses = blocs(mesure, fin), bornes = [...new Set([0, fin, ...poses.flatMap(b => [b.debut, b.fin])])].sort((a, b) => a - b);
            for (let i = 1; i < bornes.length; i++) {
                const milieu = (bornes[i - 1] + bornes[i]) / 2;
                const ici = poses.filter(b => b.debut <= milieu && milieu < b.fin).sort((a, b) => b.ligne - a.ligne)[0];
                const famille = ici && ici.famille in FAMILLES ? ici.famille : 'commande';
                total[famille] = (total[famille] || 0) + bornes[i] - bornes[i - 1];
            }
        }
        return total;
    }

    // ----------------------------------------------------------------
    //  AFFICHAGE
    // ----------------------------------------------------------------
    function rendre() {
        if (!donnees) return;
        cacherBulle();
        const liste = actions();
        if (!liste.length) {
            $('reac-titre').textContent = 'Temps de réaction';
            $('reac-sous-titre').textContent = '';
            message(donnees.mesures.length ? 'Aucune mesure avec ces filtres.'
                : 'Aucune mesure pour l\'instant. Donne quelques ordres au COVAS, puis reviens ici.');
            return;
        }
        message('');
        const action = liste.find(a => a.cle === choisie) || null;
        if (!action) choisie = execution = null;
        const mesure = action && (action.mesures.includes(execution) ? execution : action.typique);

        const toutes = liste.flatMap(a => a.mesures);
        // Un clic répond en quelques millisecondes : mélangé à la voix, il fausserait le chiffre
        const voix = toutes.filter(m => m.genre === 'voix'), resume = voix.length ? voix : toutes;
        $('reac-titre').textContent = `${voix.length ? 'À la voix, le' : 'Le'} COVAS réagit en ${temps(mediane(resume.map(m => m.reaction)))} (médiane)`;
        $('reac-sous-titre').textContent = `${pluriel(toutes.length, 'mesure')}, ${pluriel(liste.length, 'action')}. `
            + 'Réaction : la première touche envoyée au jeu, ou le premier son.';
        const montrees = (action ? [mesure] : liste.map(a => a.typique)).map(m => ({ mesure: m, fin: limite(m) }));
        rendreLegende(montrees);
        $('reac-retour').hidden = !action;
        if (action) rendreAction(action, mesure); else rendreTout(liste, montrees);
    }

    function rendreLegende(montrees) {
        const total = parts(montrees), somme = Object.values(total).reduce((a, b) => a + b, 0) || 1;
        $('reac-legende').replaceChildren(...Object.keys(FAMILLES).filter(f => total[f] > 0).map(f => {
            const li = creer('li'), part = 100 * total[f] / somme;
            li.append(creer('i'), FAMILLES[f], creer('b', '', part < 1 ? '< 1 %' : `${Math.round(part)} %`));
            li.style.setProperty('--couleur', couleur(f));
            return li;
        }));
    }

    /** Un bloc du graphique, placé en % de la largeur ; `infos` : lignes de la bulle. */
    function bloc({ nom, debut, fin, ligne, total, teinte, famille, infos, clic, classe = '' }) {
        const e = creer(clic ? 'button' : 'div', `bloc ${classe}`), largeur = 100 * (fin - debut) / total;
        e.style.left = `${100 * debut / total}%`;
        e.style.width = `${largeur}%`;
        e.style.top = `${ligne * 1.9}rem`;
        if (teinte) e.style.setProperty('--couleur', teinte);
        if (famille) e.dataset.famille = famille;
        if (largeur / 100 * $('reac-flammes').clientWidth >= LARGEUR_NOM) e.textContent = nom; else e.classList.add('fin');
        if (clic) { e.type = 'button'; e.onclick = clic; e.setAttribute('aria-label', [nom, ...infos].join(', ')); }
        e.onmousemove = ev => montrerBulle(nom, infos, ev.clientX, ev.clientY);
        e.onmouseleave = e.onblur = cacherBulle;
        e.onfocus = () => { const r = e.getBoundingClientRect(); montrerBulle(nom, infos, r.left, r.bottom); };
        return e;
    }

    function etapesEnBlocs(mesure, fin, decalage, total, ligne) {
        return blocs(mesure, fin).map(b => bloc({
            nom: b.nom, debut: decalage + b.debut, fin: decalage + b.fin, ligne: ligne + b.ligne, total,
            teinte: couleur(b.famille), famille: b.famille,
            infos: [temps(b.entiere) + (b.coupee ? ` (${temps(b.fin - b.debut)} montrées)` : ''), `Commence à ${temps(b.debut)}`],
        }));
    }

    /** Trait clair : l'instant où le commandant perçoit la réaction. */
    function repere(part, ligne = 0) {
        const trait = creer('span', 'effet');
        trait.style.left = `${100 * part}%`;
        trait.style.top = `${ligne * 1.9}rem`;
        return trait;
    }

    function poser(elements) {
        const zone = $('reac-flammes');
        zone.replaceChildren(...elements);
        const bas = Math.max(...[...zone.querySelectorAll('.bloc')].map(b => parseFloat(b.style.top)));
        zone.style.height = `${bas + 1.75}rem`;
    }

    function choisir(cle, mesure = null) { choisie = cle; execution = mesure; rendre(); }

    function rendreTout(liste, montrees) {
        const total = montrees.reduce((s, m) => s + m.fin, 0);
        $('reac-graphe-titre').textContent = 'Toutes les actions, de la plus lente à la plus rapide';
        $('reac-axe').replaceChildren();
        const elements = [bloc({ nom: 'Toutes les actions', debut: 0, fin: total, ligne: 0, total, classe: 'racine', infos: [pluriel(liste.length, 'action')] })];
        let x = 0;
        liste.forEach((a, i) => {
            const { mesure, fin } = montrees[i];
            elements.push(bloc({ nom: `${a.nom} · ${temps(a.mediane)}`, debut: x, fin: x + fin, ligne: 1, total, teinte: 'var(--f-action)',
                infos: [`Réaction médiane : ${temps(a.mediane)}`, `${pluriel(a.mesures.length, 'mesure')}, la plus lente : ${temps(a.max)}`, 'Clic : agrandir'],
                clic: () => choisir(a.cle) }), ...etapesEnBlocs(mesure, fin, x, total, 2));
            if (fin > mesure.reaction) elements.push(repere((x + mesure.reaction) / total, 2));
            x += fin;
        });
        poser(elements);
        $('reac-aide').textContent = 'Plus un bloc est large, plus il prend de temps. Trait clair : la réaction (première touche ou premier son). Clique sur une action pour l\'agrandir.';

        const plusLente = liste[0].mediane, tableau = creerTableau('Comparer les actions', ['Action', '', 'Médiane', 'Plus lente', 'Mesures']);
        for (const a of liste) {
            const tr = creer('tr'), nom = creer('td'), bouton = creer('button', '', a.nom), barre = creer('td', 'barre'), trait = creer('i');
            bouton.type = 'button';
            bouton.onclick = () => choisir(a.cle);
            nom.append(bouton);
            trait.style.width = `${100 * a.mediane / plusLente}%`;
            barre.append(trait);
            tr.append(nom, barre, creer('td', 'n', temps(a.mediane)), creer('td', 'n', temps(a.max)), creer('td', 'n', a.mesures.length));
            tableau.corps.append(tr);
        }
        $('reac-details').replaceChildren(tableau.section);
    }

    function rendreAction(action, mesure) {
        const fin = limite(mesure), elements = [];
        $('reac-graphe-titre').textContent = `${action.nom} : réaction en ${temps(mesure.reaction)}`;
        const pas = [10, 20, 50, 100, 200, 500, 1000, 2000, 5000, 10000, 30000, 60000].find(p => fin / p <= 8) || 120000, axe = [];
        for (let t = 0; t <= fin; t += pas) {
            const s = creer('span', t > 0.96 * fin ? 'fin' : '', temps(t));
            s.style.left = `${100 * t / fin}%`;
            axe.push(s);
            const trait = creer('span', 'trait');
            trait.style.left = s.style.left;
            elements.push(trait);
        }
        $('reac-axe').replaceChildren(...axe);
        elements.push(bloc({ nom: action.nom, debut: 0, fin, ligne: 0, total: fin, teinte: 'var(--f-action)', infos: [`Réaction : ${temps(mesure.reaction)}`] }),
            ...etapesEnBlocs(mesure, fin, 0, fin, 1));
        if (fin > mesure.reaction) elements.push(repere(mesure.reaction / fin));
        poser(elements);
        const effets = [nombre(mesure.touche) && `première touche à ${temps(mesure.touche)}`, nombre(mesure.son) && `voix à ${temps(mesure.son)}`].filter(Boolean);
        $('reac-aide').textContent = (mesure.texte ? `« ${mesure.texte} » : ` : '') + effets.join(', ') + (fin > mesure.reaction ? ' (trait clair : la réaction).' : '.')
            + (mesure.genre === 'voix' ? ' Le chronomètre part quand tu as fini de parler.' : mesure.genre === 'jeu' ? ' Le chronomètre part quand le COVAS lit l\'événement dans le journal du jeu.' : '');

        const etapes = creerTableau('Étapes', ['Étape', 'Début', 'Durée']);
        mesure.etapes.filter(e => e[3] < fin).sort((a, b) => a[3] - b[3]).forEach(([nom, famille, , debut, bout]) => {
            const tr = creer('tr'), td = creer('td'), pastille = creer('i', 'pastille');
            pastille.style.setProperty('--couleur', couleur(famille));
            td.append(pastille, nom);
            tr.append(td, creer('td', 'n', temps(debut)), creer('td', 'n', temps(bout - debut)));
            etapes.corps.append(tr);
        });
        const passees = creerTableau(action.mesures.length > EXECUTIONS_MAX ? `Les ${EXECUTIONS_MAX} dernières fois` : 'Chaque fois', ['Quand', 'Phrase', 'Jeu', 'Réaction']);
        action.mesures.slice(-EXECUTIONS_MAX).reverse().forEach(m => {
            const tr = creer('tr'), quand = creer('td'), date = new Date(m.date);
            const bouton = creer('button', '', isNaN(date) ? '?' : date.toLocaleString('fr-FR', { day: '2-digit', month: '2-digit', hour: '2-digit', minute: '2-digit', second: '2-digit' }));
            bouton.type = 'button';
            bouton.onclick = () => choisir(action.cle, m);
            quand.append(bouton);
            if (m === mesure) tr.setAttribute('aria-current', 'true');
            tr.append(quand, creer('td', '', m.texte || '—'), creer('td', '', m.jeu === true ? 'en jeu' : m.jeu === false ? 'hors jeu' : '—'), creer('td', 'n', temps(m.reaction)));
            passees.corps.append(tr);
        });
        $('reac-details').replaceChildren(etapes.section, passees.section);
    }

    function creerTableau(titre, colonnes) {
        const section = creer('div'), defile = creer('div', 'reac-defile'), table = creer('table'), tete = creer('thead'), ligne = creer('tr'), corps = creer('tbody');
        colonnes.forEach(c => ligne.append(creer('th', ['Début', 'Durée', 'Médiane', 'Plus lente', 'Mesures', 'Réaction'].includes(c) ? 'n' : '', c)));
        tete.append(ligne);
        table.append(tete, corps);
        defile.append(table);
        section.append(creer('h2', '', titre), defile);
        return { section, corps };
    }

    function montrerBulle(nom, infos, x, y) {
        const b = $('reac-bulle');
        b.replaceChildren(creer('b', '', nom), ...infos.map(i => creer('div', '', i)));
        b.hidden = false;
        b.style.left = `${Math.max(4, Math.min(x + 14, innerWidth - b.offsetWidth - 8))}px`;
        b.style.top = `${y + 18 + b.offsetHeight > innerHeight ? Math.max(4, y - b.offsetHeight - 10) : y + 18}px`;
    }
    function cacherBulle() { $('reac-bulle').hidden = true; }

    // ----------------------------------------------------------------
    //  COMMANDES
    // ----------------------------------------------------------------
    ['reac-session', 'reac-genre', 'reac-etendue'].forEach(id => { $(id).onchange = rendre; });
    $('reac-actualiser').onclick = actualiser;
    $('reac-retour').onclick = () => choisir(null);
    $('reac-fichier').onchange = async e => {
        const fichier = e.target.files[0];
        e.target.value = '';
        if (!fichier) return;
        try { recevoir(JSON.parse(await fichier.text())); } catch (erreur) { message(`Fichier illisible : ${erreur.message}`); }
    };
    let largeur = 0;                               // noms affichés ou non selon la place
    new ResizeObserver(() => {
        const l = $('reac-flammes').clientWidth;
        if (l && l !== largeur) { largeur = l; rendre(); }
    }).observe($('reac-flammes'));
    if (!('integre' in document.body.dataset)) window.addEventListener('pywebviewready', actualiser);
    actualiser();
})();

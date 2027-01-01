/*
 * mise_a_jour.js — Mises à jour de l'application (Backend/module/mise_a_jour.py, via app.py).
 *
 * Au lancement, l'application regarde sur GitHub si une version plus récente existe. Si oui, et
 * tant que l'écran d'accueil est affiché, une fenêtre propose : Mettre à jour / Plus tard /
 * Ignorer cette version. « Mettre à jour » télécharge (barre de progression), vérifie le fichier,
 * puis lance l'installateur : le COVAS se ferme et se rouvre tout seul.
 * En bas de l'écran d'accueil : la version installée et « Rechercher une mise à jour ».
 * Rien de tout cela hors de l'application (navigateur, téléphone) ni depuis les sources.
 */
(() => {
    'use strict';
    if (!document.body.hasAttribute('data-app')) return;

    const $ = id => document.getElementById(id);
    const api = () => window.pywebview?.api;
    const SUIVI_MS = 400;          // rafraîchissement de la barre de progression
    let offre = null;              // dernière réponse « disponible » de maj_verifier
    let suivi = null;              // minuterie du suivi du téléchargement
    let enCours = false;           // téléchargement ou installation : la fenêtre ne se ferme pas

    const taille = octets => {
        if (!octets) return '';
        if (octets >= 1e9) return `${(octets / 1e9).toFixed(1).replace('.', ',')} Go`;
        return `${Math.max(1, Math.round(octets / 1e6))} Mo`;
    };
    const texte = (cle, valeur) => { document.querySelectorAll(`[data-v="${cle}"]`).forEach(e => { e.textContent = valeur ?? ''; }); };

    // ---------------- Pied de l'écran d'accueil ----------------
    function afficherPied(reponse) {
        const pied = $('accueil-maj');
        if (!reponse || reponse.etat === 'sources') { pied.hidden = true; return; }
        pied.hidden = false;
        if (reponse.version_locale_lisible) texte('maj-version', `Version du ${reponse.version_locale_lisible}`);
    }

    async function rechercher() {
        const bouton = $('maj-rechercher');
        bouton.disabled = true;
        texte('maj-statut', 'Recherche…');
        try {
            const reponse = await api().maj_verifier(true);
            afficherPied(reponse);
            if (reponse.etat === 'disponible') { texte('maj-statut', ''); ouvrir(reponse); }
            else if (reponse.etat === 'a_jour') texte('maj-statut', 'À jour');
            else texte('maj-statut', reponse.message || 'Recherche impossible');
        } catch (_) {
            texte('maj-statut', 'Recherche impossible');
        } finally {
            bouton.disabled = false;
        }
    }

    // ---------------- Fenêtre ----------------
    function boutons(etat) {
        // etat : "offre", "telechargement", "installation", "erreur"
        const page = offre?.type === 'page';
        $('maj-oui').hidden = page || etat === 'telechargement' || etat === 'installation';
        $('maj-page').hidden = !(page || etat === 'erreur');
        $('maj-plus-tard').hidden = etat === 'telechargement' || etat === 'installation';
        $('maj-ignorer').hidden = etat !== 'offre';
        $('maj-annuler').hidden = etat !== 'telechargement';
        $('maj-progression').hidden = etat === 'offre' || (etat === 'erreur' && !$('maj-barre').value);
    }

    function ouvrir(reponse) {
        offre = reponse;
        texte('maj-locale', reponse.version_locale_lisible);
        texte('maj-nouvelle', reponse.version_lisible);
        const genre = {
            legere: `Mise à jour légère : ${taille(reponse.taille)} à télécharger. Réglages et données gardés.`,
            complete: `Mise à jour complète (modèle vocal ou bibliothèques changés) : ${taille(reponse.taille)} à télécharger. Réglages et données gardés.`,
            page: 'Cette version s’installe depuis la page de téléchargement.',
        }[reponse.type] || '';
        texte('maj-genre', genre);
        const liste = $('maj-nouveautes');
        liste.replaceChildren(...(reponse.nouveautes || []).map(ligne => {
            const li = document.createElement('li');
            li.textContent = ligne;
            return li;
        }));
        $('maj-titre-nouveautes').hidden = liste.children.length === 0;
        $('maj-oui').textContent = 'Mettre à jour';
        $('maj-barre').value = 0;
        texte('maj-erreur', '');
        texte('maj-avancement', '');
        boutons('offre');
        if (!$('fenetre-maj').open) $('fenetre-maj').showModal();
        (offre.type === 'page' ? $('maj-page') : $('maj-oui')).focus();
    }

    function fermer() {
        if (enCours) return;
        clearInterval(suivi);
        $('fenetre-maj').close();
    }

    async function telecharger() {
        texte('maj-erreur', '');
        const reponse = await api().maj_telecharger();
        if (reponse?.erreur) { erreur(reponse.erreur); return; }
        enCours = true;
        boutons('telechargement');
        texte('maj-avancement', 'Téléchargement…');
        clearInterval(suivi);
        suivi = setInterval(suivre, SUIVI_MS);
    }

    function arreterSuivi() {
        clearInterval(suivi);
        suivi = null;
    }

    async function suivre() {
        let etat;
        const tour = suivi;
        try { etat = await api().maj_progression(); } catch (_) { return; }
        if (tour !== suivi) return;          // réponse en retard : la fin a déjà été traitée
        const barre = $('maj-barre');
        if (etat.total) barre.value = Math.min(1, etat.fait / etat.total);
        if (etat.etat === 'telechargement') {
            texte('maj-avancement', `Téléchargement : ${taille(etat.fait) || '0 Mo'} sur ${taille(etat.total)}`);
        } else if (etat.etat === 'verification') {
            texte('maj-avancement', 'Vérification du fichier…');
        } else if (etat.etat === 'pret') {
            arreterSuivi();
            installer();
        } else if (etat.etat === 'annule') {
            arreterSuivi();
            enCours = false;
            texte('maj-avancement', 'Téléchargement interrompu : « Reprendre » repart où il s’est arrêté.');
            $('maj-oui').textContent = 'Reprendre';
            boutons('offre');
            $('maj-progression').hidden = false;
        } else if (etat.etat === 'erreur') {
            arreterSuivi();
            erreur(etat.message);
        }
    }

    async function installer() {
        boutons('installation');
        texte('maj-avancement', 'Installation : le COVAS va se fermer, puis se rouvrir tout seul dans quelques instants.');
        const reponse = await api().maj_installer();
        if (reponse?.erreur) erreur(reponse.erreur);
    }

    function erreur(message) {
        enCours = false;
        texte('maj-erreur', `Mise à jour impossible : ${message || 'erreur inconnue'}. Tu peux réessayer, ou télécharger la nouvelle version depuis la page.`);
        $('maj-oui').textContent = 'Réessayer';
        boutons('erreur');
    }

    // ---------------- Démarrage ----------------
    async function auLancement() {
        try {
            const reponse = await api().maj_verifier(false);
            afficherPied(reponse);
            // Pas de fenêtre par-dessus le panneau en plein vol : seulement sur l'écran d'accueil
            if (reponse.etat === 'disponible' && !reponse.ignoree && !$('ecran-accueil').hidden
                    && !document.querySelector('dialog[open]')) ouvrir(reponse);
        } catch (_) { /* pas grave : le bouton de l'accueil reste là */ }
    }

    function installer_() {
        $('maj-rechercher').onclick = rechercher;
        $('maj-oui').onclick = telecharger;
        $('maj-plus-tard').onclick = fermer;
        $('maj-page').onclick = () => { api()?.maj_page(); fermer(); };
        $('maj-ignorer').onclick = async () => {
            if (offre) await api().maj_ignorer(offre.version);
            fermer();
        };
        $('maj-annuler').onclick = () => api().maj_annuler();
        $('fenetre-maj').addEventListener('cancel', event => {       // Échap : « Plus tard »
            event.preventDefault();
            fermer();
        });
        if (api()) auLancement();
        else window.addEventListener('pywebviewready', auLancement, { once: true });
    }

    if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', installer_);
    else installer_();
})();

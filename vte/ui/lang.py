"""Interface texts. English is the key; French is looked up."""
FR = {
    "Open": "Ouvrir", "Save": "Enregistrer", "Undo": "Annuler", "Redo": "Rétablir",
    "Add text": "Ajouter un texte", "Export video": "Exporter la vidéo",
    "Drop a video here": "Déposez une vidéo ici",
    "or click to choose a file": "ou cliquez pour choisir un fichier",
    "Texts are found automatically. Your original file is never changed.":
        "Les textes sont trouvés automatiquement. Votre fichier d'origine n'est jamais modifié.",
    "Texts": "Textes", "Search": "Rechercher",
    "Type the new text here": "Tapez le nouveau texte ici",
    "Will be removed from the video": "Sera effacé de la vidéo",
    "Added text": "Texte ajouté",
    "Looking for texts…": "Recherche des textes…",
    "Stop": "Arrêter",
    "No text was found in this video. You can still add your own.":
        "Aucun texte trouvé dans cette vidéo. Vous pouvez quand même en ajouter.",
    "{n} texts found. Click one to change it.": "{n} textes trouvés. Cliquez sur un texte pour le modifier.",
    "Your previous work on this video was restored.": "Votre travail précédent sur cette vidéo a été restauré.",
    "Remove from the video": "Effacer de la vidéo", "Restore the original": "Rétablir l'original",
    "Delete this text": "Supprimer ce texte",
    "Split into separate lines": "Séparer les lignes", "Merge with the next text": "Fusionner avec le texte suivant",
    "Use this style for all edited texts": "Appliquer ce style à tous les textes modifiés",
    "More": "Plus", "Size": "Taille", "Bold": "Gras", "Italic": "Italique",
    "Text colour": "Couleur du texte", "Outline": "Contour", "Outline colour": "Couleur du contour",
    "Left": "Gauche", "Centre": "Centre", "Right": "Droite",
    "Shrink to fit": "Réduire si trop long",
    "Behind the text": "Derrière le texte",
    "Erase the original": "Effacer l'original", "Blur": "Flou", "Coloured box": "Cadre coloré",
    "Leave as it is": "Laisser tel quel", "Box colour": "Couleur du cadre", "Erase": "Effacer",
    "Start": "Début", "End": "Fin", "Show original": "Voir l'original",
    "Hold to compare with the original video": "Maintenir pour comparer avec la vidéo d'origine",
    "Play or pause (Space)": "Lecture ou pause (Espace)",
    "Exporting…": "Exportation…", "Cancel": "Annuler",
    "The new video is ready.": "La nouvelle vidéo est prête.",
    "Open the folder": "Ouvrir le dossier", "Play the video": "Lire la vidéo", "Close": "Fermer",
    "This file could not be opened.": "Ce fichier n'a pas pu être ouvert.",
    "The export failed.": "L'exportation a échoué.",
    "The search for texts failed.": "La recherche de textes a échoué.",
    "The project could not be saved.": "Le projet n'a pas pu être enregistré.",
    "The video of this project was not found. Please choose it.":
        "La vidéo de ce projet est introuvable. Veuillez la choisir.",
    "Choose another name: the original video is never replaced.":
        "Choisissez un autre nom : la vidéo d'origine n'est jamais remplacée.",
    "Search the video again": "Rechercher à nouveau dans la vidéo",
    "Language": "Langue", "Saved.": "Enregistré.",
    "Nothing has been changed yet. Export anyway?": "Rien n'a encore été modifié. Exporter quand même ?",
    "An export is running. Stop it and quit?": "Une exportation est en cours. L'arrêter et quitter ?",
    "This is an HDR video. The export will be in standard 8-bit colour and may look different.":
        "Cette vidéo est en HDR. L'exportation sera en couleur standard 8 bits et pourra paraître différente.",
    "Videos and projects": "Vidéos et projets", "All files": "Tous les fichiers", "Project": "Projet",
    "edited": "modifiée", "New text": "Nouveau texte",
}

_lang = "en"


def set_language(code: str):
    global _lang
    _lang = "fr" if code.startswith("fr") else "en"


def language() -> str:
    return _lang


def tr(s: str) -> str:
    return FR.get(s, s) if _lang == "fr" else s

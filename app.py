import gradio as gr
import yt_dlp
import os
import threading

# Variable globale pour gérer l'annulation
download_cancelled = False
current_download = None


def get_video_formats(url):
    """
    Récupère toutes les résolutions disponibles pour une vidéo

    Args:
        url: L'URL de la vidéo YouTube

    Returns:
        Liste des formats et informations de la vidéo
    """
    if not url:
        return [], "❌ Veuillez entrer une URL valide", {}

    try:
        ydl_opts = {
            'quiet': True,
            'no_warnings': True,
            'noplaylist': True,
        }

        with yt_dlp.YoutubeDL(ydl_opts) as ydl:
            info = ydl.extract_info(url, download=False)

            video_title = info.get('title', 'Vidéo sans titre')
            formats = info.get('formats', [])

            # Filtrer et organiser les formats
            quality_options = []
            format_mapping = {}
            seen_resolutions = set()

            for f in formats:
                # On veut les formats qui ont vidéo + audio ou seulement vidéo
                if f.get('vcodec') != 'none':
                    resolution = f.get('resolution', 'N/A')
                    height = f.get('height', 0)
                    fps = f.get('fps', 0)
                    filesize = f.get('filesize', 0) or f.get('filesize_approx', 0)
                    format_id = f.get('format_id', '')
                    ext = f.get('ext', 'mp4')
                    vcodec = f.get('vcodec', 'N/A')
                    acodec = f.get('acodec', 'N/A')

                    # Convertir la taille en MB
                    if filesize:
                        size_mb = filesize / (1024 * 1024)
                        size_str = f"{size_mb:.1f} MB"
                    else:
                        size_str = "Taille inconnue"

                    # Créer une clé unique pour éviter les doublons
                    key = f"{height}p_{fps}fps_{format_id}"

                    if height > 0 and key not in seen_resolutions:
                        seen_resolutions.add(key)

                        # Vérifier si audio inclus
                        has_audio = "✅" if acodec != 'none' else "❌"

                        label = f"{resolution} | {fps}fps | {size_str} | Audio: {has_audio} | Format: {ext}"
                        quality_options.append((label, format_id))
                        format_mapping[label] = format_id

            # Trier par qualité (hauteur) décroissante
            def get_height(option):
                try:
                    # Extraire la hauteur de la résolution
                    res_part = option[0].split('|')[0].strip()
                    if 'x' in res_part:
                        return int(res_part.split('x')[-1].replace('p', ''))
                    elif 'p' in res_part:
                        return int(res_part.split('p')[0])
                    return 0
                except:
                    return 0

            quality_options.sort(key=get_height, reverse=True)

            if not quality_options:
                return [], f"❌ Aucun format trouvé pour cette vidéo", {}

            # Créer les choix pour le dropdown
            choices = [opt[0] for opt in quality_options]

            return choices, f"✅ Vidéo trouvée: {video_title}\n📊 {len(choices)} formats disponibles", format_mapping

    except Exception as e:
        return [], f"❌ Erreur lors de la récupération des informations: {str(e)}", {}


def download_video(url, output_path, selected_format, format_ids_json, progress=gr.Progress()):
    """
    Télécharge une vidéo YouTube avec yt-dlp

    Args:
        url: L'URL de la vidéo YouTube
        output_path: Le chemin où sauvegarder la vidéo
        selected_format: Le format sélectionné
        format_ids_json: Dictionnaire JSON des format IDs
        progress: Objet Gradio Progress pour la barre de progression

    Returns:
        Message de statut
    """
    global download_cancelled, current_download
    download_cancelled = False

    if not url:
        return "❌ Veuillez entrer une URL valide", gr.update(visible=False)

    if not output_path:
        return "❌ Veuillez choisir un emplacement de sauvegarde", gr.update(visible=False)

    if not selected_format:
        return "❌ Veuillez sélectionner une résolution", gr.update(visible=False)

    # Vérifier si le dossier existe, sinon le créer
    if not os.path.exists(output_path):
        try:
            os.makedirs(output_path)
        except Exception as e:
            return f"❌ Erreur lors de la création du dossier: {str(e)}", gr.update(visible=False)

    def progress_hook(d):
        """Hook pour suivre la progression du téléchargement"""
        global download_cancelled

        if download_cancelled:
            raise Exception("Téléchargement annulé par l'utilisateur")

        if d['status'] == 'downloading':
            # Extraire le pourcentage de progression
            if 'total_bytes' in d:
                downloaded = d.get('downloaded_bytes', 0)
                total = d['total_bytes']
                percent = (downloaded / total) * 100
                progress(percent / 100, desc=f"📥 Téléchargement: {percent:.1f}%")
            elif '_percent_str' in d:
                percent_str = d['_percent_str'].strip().replace('%', '')
                try:
                    percent = float(percent_str)
                    progress(percent / 100, desc=f"📥 Téléchargement: {percent:.1f}%")
                except:
                    progress(0.5, desc="📥 Téléchargement en cours...")
        elif d['status'] == 'finished':
            progress(1.0, desc="✅ Téléchargement terminé, traitement...")

    try:
        progress(0, desc="🔍 Préparation du téléchargement...")

        # Récupérer le format_id correspondant
        import json
        format_ids = json.loads(format_ids_json) if format_ids_json else {}
        format_id = format_ids.get(selected_format)

        if not format_id:
            return "❌ Format invalide sélectionné", gr.update(visible=False)

        # Configuration de yt-dlp
        ydl_opts = {
            'format': f'{format_id}+bestaudio/best',  # Télécharge le format sélectionné + meilleur audio
            'outtmpl': os.path.join(output_path, '%(title)s.%(ext)s'),
            'progress_hooks': [progress_hook],
            'quiet': False,
            'no_warnings': False,
            'noplaylist': True,
            'merge_output_format': 'mp4',  # Fusionner en MP4
            'socket_timeout': 60,  # Timeout de 60 secondes
            'retries': 10,  # Nombre de tentatives
            'fragment_retries': 10,  # Tentatives pour les fragments
            'http_chunk_size': 10485760,  # Taille des chunks: 10MB
        }

        with yt_dlp.YoutubeDL(ydl_opts) as ydl:
            current_download = ydl

            # Récupérer les informations de la vidéo
            info = ydl.extract_info(url, download=False)
            video_title = info.get('title', 'vidéo')

            if download_cancelled:
                return "🚫 Téléchargement annulé", gr.update(visible=False)

            progress(0.1, desc=f"📥 Début du téléchargement de '{video_title}'...")

            # Télécharger la vidéo
            ydl.download([url])

            if download_cancelled:
                return "🚫 Téléchargement annulé", gr.update(visible=False)

            current_download = None
            return f"✅ Téléchargement terminé!\n\nTitre: {video_title}\nRésolution: {selected_format}\nEmplacement: {output_path}", gr.update(
                visible=False)

    except Exception as e:
        current_download = None
        if download_cancelled or "annulé" in str(e).lower():
            return "🚫 Téléchargement annulé par l'utilisateur", gr.update(visible=False)
        return f"❌ Erreur lors du téléchargement: {str(e)}", gr.update(visible=False)


def cancel_download():
    """Annule le téléchargement en cours"""
    global download_cancelled
    download_cancelled = True
    return "⏳ Annulation en cours...", gr.update(visible=False)


# Créer l'interface Gradio
with gr.Blocks(title="Téléchargeur YouTube") as interface:
    gr.Markdown("# 📥 Téléchargeur de Vidéos YouTube")
    gr.Markdown("Téléchargez des vidéos YouTube dans la résolution de votre choix")

    # Variable pour stocker les format IDs
    format_ids_state = gr.State(value="{}")

    with gr.Row():
        with gr.Column():
            url_input = gr.Textbox(
                label="URL de la vidéo YouTube",
                placeholder="https://www.youtube.com/watch?v=...",
                lines=1
            )

            check_btn = gr.Button("🔍 Vérifier les résolutions disponibles", variant="secondary")

            video_info = gr.Textbox(
                label="Informations de la vidéo",
                lines=2,
                interactive=False
            )

            format_dropdown = gr.Dropdown(
                label="Choisir une résolution",
                choices=[],
                interactive=True,
                visible=False
            )

            path_input = gr.Textbox(
                label="Emplacement de sauvegarde",
                placeholder="Entrez le chemin complet du dossier",
                lines=1,
                value=os.path.expanduser("~/Downloads")
            )

            gr.Markdown("""
            💡 **Astuce:** Pour trouver le chemin d'un dossier:
            - **Windows:** Ouvrez le dossier → Cliquez dans la barre d'adresse → Copiez le chemin
            - **Mac/Linux:** Faites un clic droit sur le dossier → "Copier le chemin"
            """)

            with gr.Row():
                download_btn = gr.Button("📥 Télécharger", variant="primary", scale=2, visible=False)
                cancel_btn = gr.Button("🚫 Annuler", variant="stop", scale=1, visible=False)

        with gr.Column():
            output = gr.Textbox(
                label="Statut",
                lines=8,
                interactive=False
            )

    gr.Markdown("""
    ### 📝 Instructions:
    1. Copiez l'URL de la vidéo YouTube que vous souhaitez télécharger
    2. Cliquez sur "Vérifier les résolutions disponibles"
    3. Choisissez la résolution souhaitée dans la liste (avec taille et audio)
    4. Entrez le chemin complet du dossier où sauvegarder la vidéo
    5. Cliquez sur le bouton "Télécharger"
    6. Suivez la progression avec la barre de chargement
    7. Vous pouvez annuler à tout moment avec le bouton "Annuler"

    **Légende:** ✅ = Audio inclus | ❌ = Pas d'audio (nécessite fusion)
    """)


    # Vérifier les formats disponibles
    def update_formats(url):
        choices, info, format_ids = get_video_formats(url)
        import json
        if choices:
            return (
                gr.update(choices=choices, visible=True, value=choices[0] if choices else None),
                info,
                gr.update(visible=True),
                json.dumps(format_ids)
            )
        else:
            return gr.update(visible=False), info, gr.update(visible=False), "{}"


    check_btn.click(
        fn=update_formats,
        inputs=[url_input],
        outputs=[format_dropdown, video_info, download_btn, format_ids_state]
    )

    # Télécharger la vidéo
    download_btn.click(
        fn=lambda: gr.update(visible=True),
        inputs=None,
        outputs=cancel_btn,
        queue=False
    ).then(
        fn=download_video,
        inputs=[url_input, path_input, format_dropdown, format_ids_state],
        outputs=[output, cancel_btn]
    )

    cancel_btn.click(
        fn=cancel_download,
        inputs=None,
        outputs=[output, cancel_btn],
        queue=False
    )

# Lancer l'application
if __name__ == "__main__":
    interface.launch(share=False)
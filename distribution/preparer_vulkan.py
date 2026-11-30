"""
preparer_vulkan.py — Prépare la reconnaissance vocale sur carte AMD (whisper.cpp en Vulkan).

    .venv\\Scripts\\python.exe distribution\\preparer_vulkan.py

Remplit Backend/module/modele_vocal_vulkan/ avec :
  - whisper-server.exe (+ DLL) : whisper.cpp compilé avec Vulkan ;
  - ggml-large-v3-turbo-q5_0.bin et ggml-small-q5_1.bin : les modèles (Hugging Face, ggerganov/whisper.cpp).

Pour compiler whisper-server il faut, sur ce PC : git, CMake, Visual Studio 2022 (outils C++) et le
Vulkan SDK (https://vulkan.lunarg.com, variable VULKAN_SDK). Pas besoin du SDK pour *utiliser* le
COVAS : seul le pilote AMD (Vulkan inclus) suffit. Option --serveur CHEMIN : copier un whisper-server.exe
déjà compilé (dossier de ses DLL compris) au lieu de le construire.
"""
import argparse
import os
import shutil
import subprocess
import sys
import urllib.request

ICI = os.path.dirname(os.path.abspath(__file__))
RACINE = os.path.dirname(ICI)
DESTINATION = os.path.join(RACINE, "Backend", "module", "modele_vocal_vulkan")
SOURCES = os.path.join(RACINE, ".construction", "whisper.cpp")
DEPOT = "https://github.com/ggml-org/whisper.cpp"
MODELES = ["ggml-large-v3-turbo-q5_0.bin", "ggml-small-q5_1.bin"]
URL_MODELE = "https://huggingface.co/ggerganov/whisper.cpp/resolve/main/{}"


def telecharger(nom):
    fichier = os.path.join(DESTINATION, nom)
    if os.path.isfile(fichier):
        print(f"{nom} : déjà là")
        return
    print(f"Téléchargement de {nom}...")
    with urllib.request.urlopen(URL_MODELE.format(nom)) as reponse, open(fichier + ".part", "wb") as sortie:
        shutil.copyfileobj(reponse, sortie)
    os.replace(fichier + ".part", fichier)


def construire():
    if not os.environ.get("VULKAN_SDK"):
        raise SystemExit("Vulkan SDK introuvable (variable VULKAN_SDK) : https://vulkan.lunarg.com")
    if not os.path.isdir(SOURCES):
        subprocess.run(["git", "clone", "--depth", "1", DEPOT, SOURCES], check=True)
    # Dossier de compilation court : la sous-compilation des shaders Vulkan imbrique des chemins très
    # longs, et MSBuild échoue au-delà de 260 caractères (FTK1011) depuis un dossier .claude\worktrees\...
    build = os.path.join(os.environ.get("TEMP") or SOURCES, "covas-whisper-vulkan")
    # GGML_NATIVE=OFF : code processeur pour tous les PC (AVX2), pas seulement celui qui compile
    subprocess.run(["cmake", "-S", SOURCES, "-B", build, "-DGGML_VULKAN=1", "-DGGML_NATIVE=OFF", "-DWHISPER_BUILD_SERVER=ON",
                    "-DWHISPER_BUILD_EXAMPLES=ON"], check=True)
    subprocess.run(["cmake", "--build", build, "--config", "Release", "--target", "whisper-server"], check=True)
    for dossier in (os.path.join(build, "bin", "Release"), os.path.join(build, "bin")):
        if os.path.isfile(os.path.join(dossier, "whisper-server.exe")):
            return dossier
    raise SystemExit("whisper-server.exe introuvable après la compilation")


def copier(dossier_serveur):
    for nom in os.listdir(dossier_serveur):
        if nom.lower().endswith((".exe", ".dll")) and not nom.lower().startswith(("test", "whisper-bench")):
            shutil.copy2(os.path.join(dossier_serveur, nom), os.path.join(DESTINATION, nom))
            print(f"copié : {nom}")
    copier_runtime()


# whisper-server.exe et ses DLL demandent le runtime Visual C++ (dumpbin /dependents). Un PC sans le
# « Visual C++ Redistributable » ne le démarrerait pas : ces DLL sont livrées à côté (permis par Microsoft).
RUNTIME = {"Microsoft.VC143.CRT": ["msvcp140.dll", "vcruntime140.dll", "vcruntime140_1.dll"],
           "Microsoft.VC143.OpenMP": ["vcomp140.dll"]}


def copier_runtime():
    import glob
    racines = sorted(glob.glob(os.path.join(os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)"),
                                            "Microsoft Visual Studio", "*", "*", "VC", "Redist", "MSVC", "*", "x64")))
    for sous_dossier, noms in RUNTIME.items():
        dossiers = [os.path.join(r, sous_dossier) for r in racines if os.path.isdir(os.path.join(r, sous_dossier))]
        if not dossiers:
            raise SystemExit(f"{sous_dossier} introuvable : installe les outils C++ de Visual Studio")
        for nom in noms:
            shutil.copy2(os.path.join(dossiers[-1], nom), os.path.join(DESTINATION, nom))
            print(f"copié : {nom} (runtime Visual C++)")


def main():
    analyse = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    analyse.add_argument("--serveur", help="dossier d'un whisper-server.exe déjà compilé (avec ses DLL)")
    analyse.add_argument("--sans-modeles", action="store_true")
    options = analyse.parse_args()
    os.makedirs(DESTINATION, exist_ok=True)
    dossier = options.serveur or construire()
    if not os.path.isfile(os.path.join(dossier, "whisper-server.exe")):
        raise SystemExit(f"whisper-server.exe absent de {dossier}")
    copier(dossier)
    if not options.sans_modeles:
        for nom in MODELES:
            telecharger(nom)
    print("\nPrêt. Au prochain lancement, le COVAS essaie la carte AMD (Vulkan) et garde le premier "
          "réglage assez rapide (voir diagnostic : « Modèle vocal »).")


if __name__ == "__main__":
    sys.exit(main())

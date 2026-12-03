
import streamlit as st
import os

from utils.file_validation import FilenameValidator
from utils.upload import upload_workbook
from utils.excel_validator import validate_excel_sheets
from databricks.sdk import WorkspaceClient

st.set_page_config(page_title="LinkedIn Analytics Ingestion", layout="centered")

st.title("LinkedIn Analytics Ingestion App")
st.write("Upload your LinkedIn Analytics Excel export files here.")

uploaded_files = st.file_uploader("Choose Excel file(s)", type="xlsx", accept_multiple_files=True)

if uploaded_files:
    st.divider()
    

    # Validate all files first
    valid_files = []
    for uploaded_file in uploaded_files:
        with st.expander(f"📄 {uploaded_file.name}", expanded=True):
            # 1. Validate Filename
            validator = FilenameValidator(uploaded_file.name)
            if not validator.is_valid_format():
                st.error(
                    "❌ Invalid filename format. Expected one of:\n"
                    "- AggregateAnalytics_{Profile Name}_YYYY-MM-DD_YYYY-MM-DD.xlsx\n"
                    "- Content_YYYY-MM-DD_YYYY-MM-DD_ProfileName.xlsx"
                )
                continue

            # 2. Validate Content (Sheets)
            required_sheets = ["DISCOVERY", "ENGAGEMENT", "FOLLOWERS", "TOP POSTS"]
            is_valid, error_msg = validate_excel_sheets(uploaded_file, required_sheets)
            if not is_valid:
                st.error(f"❌ {error_msg}")
                continue
            
            st.success(f"✅ Valid — all required sheets present.")
            valid_files.append(uploaded_file)

    # Ingest button — only shown if at least one valid file
    if valid_files:
        st.divider()
        st.info(f"{len(valid_files)} of {len(uploaded_files)} file(s) ready to upload.")
        if st.button(f"Upload {len(valid_files)} File(s)"):
            required_settings = ("LANDING_CATALOG", "LANDING_SCHEMA", "LANDING_VOLUME", "INGESTION_FOLDER")
            if any(not os.environ.get(name, "").strip() for name in required_settings):
                st.error("Upload unavailable: the operator must configure the landing destination.")
                st.stop()
            landing_catalog, landing_schema, landing_volume, ingestion_folder = (
                os.environ[name] for name in required_settings
            )
            w = WorkspaceClient()

            progress = st.progress(0, text="Starting upload...")
            completed = 0
            for i, uploaded_file in enumerate(valid_files):
                try:
                    progress.progress((i) / len(valid_files), text=f"Uploading {uploaded_file.name}...")
                    upload_workbook(w, uploaded_file.name, uploaded_file.getvalue(),
                                    catalog=landing_catalog, schema=landing_schema,
                                    volume=landing_volume, folder=ingestion_folder)
                    completed += 1
                    st.success(f"✅ Uploaded: `{uploaded_file.name}`")
                except Exception as e:
                    st.error(f"❌ Upload not confirmed: {uploaded_file.name}. {e}")
                    st.warning("An existing file is never replaced. Ask the operator to reconcile this upload before retrying; keep the original export.")
                    break
            progress.progress(1.0, text=f"Uploads confirmed: {completed}/{len(valid_files)}. Pipeline processing is separate.")

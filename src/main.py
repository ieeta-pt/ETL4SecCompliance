import asyncio
import logging
import os
import sys
import time

from components.extract_compoment import convert_to_markdown, extract_metadata, write_to_file
from components.transform_compoment import parse_md, dump_cdm_instances
from components.load_compoment import load_cdm_instances, persist_data
from components.indexer import index_data
from components.validation_compoment import validate_cdm_instances, dump_validation_report

from dependencies.database import get_mongo_client, get_elasticsearch_client, is_mongo_available
from utils.cli import parse_args
from utils.execution_times import summarize_runs, write_execution_times
from utils.metadata import load_metadata, find_framework_metadata

logger = logging.getLogger(__name__)

if os.name == 'nt':
    os.environ["HF_HUB_DISABLE_SYMLINKS"] = "1"


async def run_pipeline(data_path: str, output_path: str) -> None:
    parsed = parse_args(sys.argv[1:])
    if parsed is None:
        return
    pipeline_components, runs, save_times = parsed

    print("[INFO] Running " + pipeline_components + " component(s), " + str(runs) + " run(s) per file")

    metadata = load_metadata()
    execution_times = {}

    for file in os.listdir(data_path):
        if file[-4:] != ".pdf":
            continue

        input_file = os.path.join(data_path, file)
        base_name = os.path.splitext(file)[0]
        markdown_file = os.path.join(output_path, "01-markdown", f"{base_name}.md")
        cdm_file = os.path.join(output_path, "02-cdm-instances", f"{base_name}.json")
        validation_file = os.path.join(output_path, "03-validation", f"{base_name}.json")
        #print("file:", file + "\ninput_file:", input_file + "\nbase_name:", base_name + "\nmarkdown_file:", markdown_file + "\ncdm_file:", cdm_file)
        
        # find metadata for current file
        match = find_framework_metadata(metadata, base_name)
        framework_metadata = None
        if match is not None:
            framework_key, framework_metadata = match
            print("[INFO] Found framework '" + framework_key + "' metadata for file '" + file +"'")

        if framework_metadata is None:
            print("[ERROR] No metadata found for file '" + file +"'")
            continue

        runs_times = []
        for run in range(runs):
            if runs > 1:
                print("[INFO] Run " + str(run + 1) + "/" + str(runs) + " for '" + file + "'")

            file_times = {}

            # extract
            if pipeline_components in ["extract", "all"]:
                t0 = time.perf_counter()
                text_result = convert_to_markdown(input_file, framework_metadata["file_props"])
                doc_metadata = extract_metadata(input_file)
                write_to_file(markdown_file, doc_metadata, text_result)
                file_times["extract"] = time.perf_counter() - t0

            # transform
            if pipeline_components in ["transform", "all"]:
                t0 = time.perf_counter()
                cdm_instances = parse_md(markdown_file, framework_metadata["details"])
                dump_cdm_instances(cdm_file, cdm_instances)
                file_times["transform"] = time.perf_counter() - t0

            # validate
            if pipeline_components in ["validate", "all"]:
                t0 = time.perf_counter()
                cdm_instances = load_cdm_instances(cdm_file)
                validation_results = validate_cdm_instances(markdown_file, cdm_instances, framework_metadata["details"])
                validation_summary = dump_validation_report(validation_file, validation_results)
                file_times["validate"] = time.perf_counter() - t0
                print("[INFO] Validation summary for '" + file + "':", validation_summary)

            # load
            if pipeline_components in ["load", "all"]:
                t0 = time.perf_counter()
                mongodb_client = get_mongo_client()

                if await is_mongo_available(mongodb_client):
                    cdm_instances = load_cdm_instances(cdm_file)
                    await persist_data(mongodb_client, framework_metadata["details"]["name"], cdm_instances)
                    file_times["load"] = time.perf_counter() - t0
                else:
                    print("[ERROR] Could not connect to MongoDB, skipping load for file '" + file + "'")

            # index
            if pipeline_components in ["index", "all"]:
                t0 = time.perf_counter()
                es_client = get_elasticsearch_client()
                cdm_instances = load_cdm_instances(cdm_file)
                index_data(es_client, cdm_instances)
                file_times["index"] = time.perf_counter() - t0

            file_times["total"] = sum(file_times.values())
            runs_times.append(file_times)

        execution_times[file] = summarize_runs(runs_times)
        means = {k: v["mean"] for k, v in execution_times[file].items()}
        print("[INFO] Mean execution times (s) over " + str(runs) + " run(s) for '" + file + "':", means)

    if save_times:
        write_execution_times(output_path, pipeline_components, runs, execution_times)



if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    data_folder = "./data/"
    data_output_folder = "./data-output/"

    asyncio.run(run_pipeline(data_folder, data_output_folder))




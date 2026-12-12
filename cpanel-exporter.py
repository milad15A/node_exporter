import subprocess
import json
import argparse
import os
from flask import Flask, Response

from account_collection import AccountCollector, SnapshotCache
from cloudlinux_client import CloudLinuxClient
from cloudlinux_faults import CloudLinuxFaultClient, CloudLinuxFaultSnapshotCache
from uapi_resource_client import UAPIResourceClient
from whm_api_client import WHMAPIClient
from whm_metrics import render_whm_metrics

app = Flask(__name__)
cloudlinux_client = CloudLinuxClient()
uapi_resource_client = UAPIResourceClient()
whm_client = WHMAPIClient()
account_collector = AccountCollector(whm_client, uapi_resource_client, cloudlinux_client)
snapshot_cache = SnapshotCache(account_collector)
fault_snapshot_cache = CloudLinuxFaultSnapshotCache(
    CloudLinuxFaultClient(
        period=os.environ.get("CLOUDLINUX_FAULT_PERIOD", "5m"),
    ),
    refresh_seconds=float(os.environ.get("CLOUDLINUX_FAULT_REFRESH_SECONDS", "60")),
)
fault_snapshot_cache.start()


def fetch_cpanel_metrics():
    """Fetches general metrics data from cPanel. It then parses the output as JSON and extracts the metrics data."""
    cmd = ['uapi', '--output=json', 'StatsBar', 'get_stats',
           'display=bandwidthusage|diskusage|addondomains|autoresponders|cachedlistdiskusage|cachedmysqldiskusage'
           '|cpanelversion|emailaccounts|emailfilters|emailforwarders|filesusage|ftpaccounts|hostingpackage|hostname'
           '|kernelversion|machinetype|operatingsystem|mailinglists|mysqldatabases|mysqldiskusage|mysqlversion'
           '|parkeddomains|perlversion|phpversion|shorthostname|sqldatabases|subdomains|cachedpostgresdiskusage'
           '|postgresqldatabases|postgresdiskusage']
    result = subprocess.run(cmd, capture_output=True, text=True)

    data = result.stdout
    parsed_data = json.loads(data)
    metrics = parsed_data['result']['data']

    return metrics


def construct_labels(metrics):
    """This function constructs the labels string from metric items, including user and IP."""
    user_ip_cmd = ['uapi', '--output=json', 'Variables', 'get_user_information']
    user_ip_result = subprocess.run(user_ip_cmd, capture_output=True, text=True)

    user_ip_data = json.loads(user_ip_result.stdout)
    user = user_ip_data['result']['data']['user']
    ip = user_ip_data['result']['data']['ip']

    labels_dict = {}
    for item in metrics:
        if 'value' in item and isinstance(item['value'], str) and item['name'] not in ['diskusage', 'bandwidthusage']:
            labels_dict[item['name']] = item['value'].replace('"', '\\"')

    labels_dict['user'] = user
    labels_dict['ip'] = ip

    return ",".join(f'{key}="{value}"' for key, value in labels_dict.items())


def fetch_resource_usage_metrics():
    """Fetches resource usage (CPU, MEM, processes,etc.) metrics data from cPanel. It then parses the output as JSON
    and extracts the resource metrics data."""
    cmd = ['uapi', '--output=json', 'ResourceUsage', 'get_usages']
    result = subprocess.run(cmd, capture_output=True, text=True)

    if result.stderr:
        app.logger.error("Error executing uapi for Resource Usage metrics: " + result.stderr)
        return []

    resource_data = json.loads(result.stdout)

    if resource_data['result']['status'] == 0 and resource_data['result']['errors']:
        error_message = resource_data['result']['errors'][0]
        app.logger.error(f"Error fetching resource usage metrics: {error_message}")
        return []

    resource_metrics = resource_data['result']['data']
    if resource_metrics is None:
        app.logger.warning("No Resource usage data found.")
        return []

    return resource_metrics


def format_resource_usage_metrics(resource_metrics, labels_string):
    """Formats resource usage metrics by extracting relevant information from the input data and constructing
    formatted strings for each metric."""
    formatted_metrics_output = []
    for metric in resource_metrics:
        metric_id = metric['id']
        usage = metric['usage']
        maximum = metric.get('maximum')
        if metric_id in ['lvecpu', 'lveep', 'lvememphy', 'lveiops', 'lveio', 'lvenproc']:
            metric_value = float(usage)
            metric_name = f"cpanel_{metric_id[3:]}"
            if metric_id in ['lvecpu', 'lvememphy'] and maximum:
                metric_percent = round((metric_value / float(maximum)) * 100, 2)
                formatted_metrics_output.append(
                    f"{metric_name}_percent{{{labels_string}}} {metric_percent}")
            formatted_metrics_output.append(
                f"{metric_name}{{{labels_string}}} {metric_value}")

    return formatted_metrics_output


def fetch_mysql_db_metrics():
    """Fetches mysql database metrics data from cPanel. It then parses the output as JSON and extracts the mysql
    database metrics data."""
    cmd = ['uapi', '--output=json', 'Mysql', 'list_databases']
    result = subprocess.run(cmd, capture_output=True, text=True)

    if result.stderr:
        app.logger.error("Error executing uapi for MySQL database metrics: " + result.stderr)
        return []

    mysql_db_data = json.loads(result.stdout)

    if mysql_db_data['result']['status'] == 0 and mysql_db_data['result']['errors']:
        error_message = mysql_db_data['result']['errors'][0]
        if "You do not have the feature" in error_message:
            app.logger.warning(f"MySQL feature unavailable: {error_message}")
            return []

    mysql_db_metrics = mysql_db_data['result']['data']
    if mysql_db_metrics is None:
        app.logger.warning("No MySQL databases found or the feature is disabled.")
        return []

    return mysql_db_metrics


def format_mysql_db_metrics(mysql_db_metrics, labels_string):
    """Formats mysql database metrics by extracting relevant information from the input data and constructing
    formatted strings the metric."""
    mysql_db_metrics_output = []
    for db in mysql_db_metrics:
        database_name = db['database']
        disk_usage_bytes = db['disk_usage']

        formatted_metric = f"cpanel_mysql_db_disk_usage{{db=\"{database_name}\",{labels_string}}} {disk_usage_bytes}"
        mysql_db_metrics_output.append(formatted_metric)

    return mysql_db_metrics_output


def fetch_postgres_db_metrics():
    """Fetches postgresql database metrics data from cPanel. It then parses the output as JSON and extracts the
    postgresql database metrics data."""
    cmd = ['uapi', '--output=json', 'Postgresql', 'list_databases']
    result = subprocess.run(cmd, capture_output=True, text=True)

    if result.stderr:
        app.logger.error("Error executing uapi for PostgreSQL database metrics: " + result.stderr)
        return []

    pg_data = json.loads(result.stdout)

    if pg_data['result']['status'] == 0 and pg_data['result']['errors']:
        error_message = pg_data['result']['errors'][0]
        if "You do not have the feature" in error_message:
            app.logger.warning(f"PostgreSQL feature unavailable: {error_message}")
            return []

    pg_metrics = pg_data['result']['data']
    if pg_metrics is None:
        app.logger.warning("No PostgreSQL databases found or the feature is disabled.")
        return []

    return pg_metrics


def format_postgres_db_metrics(pg_metrics, labels_string):
    """Formats postgresql database metrics by extracting relevant information from the input data and constructing
    formatted strings the metric."""
    pg_metrics_output = []
    for db in pg_metrics:
        database_name = db['database']
        disk_usage_bytes = db['disk_usage']

        formatted_metric = f"cpanel_postgres_db_disk_usage{{db=\"{database_name}\",{labels_string}}} {disk_usage_bytes}"
        pg_metrics_output.append(formatted_metric)

    return pg_metrics_output


def fetch_email_metrics():
    """Fetches email metrics data from cPanel. It then parses the output as JSON and extracts the email metrics data."""
    cmd = ['uapi', '--output=json', 'Email', 'list_pops_with_disk']
    result = subprocess.run(cmd, capture_output=True, text=True)

    if result.stderr:
        app.logger.error("Error executing uapi for Email accounts metrics: " + result.stderr)
        return []

    email_data = json.loads(result.stdout)

    if email_data['result']['status'] == 0 and email_data['result']['errors']:
        error_message = email_data['result']['errors'][0]
        if "You do not have the feature" in error_message:
            app.logger.warning(f"Email accounts feature unavailable: {error_message}")
            return []

    email_metrics = email_data['result']['data']
    if email_metrics is None:
        app.logger.warning("No Email accounts found or the feature is disabled.")
        return []

    return email_metrics


def format_email_metrics(email_metrics, labels_string):
    """Formats email metrics by extracting relevant information from the input data and constructing formatted
    strings for the metric."""
    email_metrics_output = []
    for email_info in email_metrics:
        email = email_info['email']
        disk_used_bytes = int(email_info['_diskused'])

        formatted_metric = f"cpanel_email_disk_usage{{email=\"{email}\",{labels_string}}} {disk_used_bytes}"
        email_metrics_output.append(formatted_metric)

    return email_metrics_output


def fetch_ftp_metrics():
    """Fetches ftp metrics data from cPanel. It then parses the output as JSON and extracts the ftp metrics data."""
    cmd = ['uapi', '--output=json', 'Ftp', 'list_ftp_with_disk']
    result = subprocess.run(cmd, capture_output=True, text=True)

    if result.stderr:
        app.logger.error("Error executing uapi for Email accounts metrics: " + result.stderr)
        return []

    ftp_data = json.loads(result.stdout)

    if ftp_data['result']['status'] == 0 and ftp_data['result']['errors']:
        error_message = ftp_data['result']['errors'][0]
        if "You do not have the feature" in error_message:
            app.logger.warning(f"FTP accounts feature unavailable: {error_message}")
            return []

    ftp_metrics = ftp_data['result']['data']
    if ftp_metrics is None:
        app.logger.warning("No FTP accounts found or the feature is disabled.")
        return []

    return ftp_metrics


def format_ftp_metrics(ftp_metrics, labels_string):
    """Formats ftp metrics by extracting relevant information from the input data and constructing formatted strings
    for the metric."""
    ftp_metrics_output = []
    for ftp_info in ftp_metrics:
        ftp = ftp_info['login']
        disk_used_mb = float(ftp_info['_diskused'])
        disk_used_bytes = int(disk_used_mb * 1024 * 1024)

        formatted_metric = f"cpanel_ftp_account_disk_usage{{ftp_account=\"{ftp}\",{labels_string}}} {disk_used_bytes}"
        ftp_metrics_output.append(formatted_metric)

    return ftp_metrics_output


@app.route('/metrics')
def metrics():
    """Return the WHM-wide account and server metrics in Prometheus format."""
    try:
        snapshot = snapshot_cache.get_snapshot()

        return Response(
            render_whm_metrics(
                snapshot.accounts,
                snapshot.resource_usage,
                snapshot.cloudlinux_usage,
                fault_snapshot_cache.snapshot(),
            ),
            mimetype='text/plain',
        )
    except Exception as e:
        app.logger.error(f"Failed to generate metrics: {str(e)}")
        return Response("Internal server error", status=500, mimetype='text/plain')


def parse_arguments():
    """Sets up an argument parser with a description and a default value for the port argument. It then returns the
    parsed arguments."""
    parser = argparse.ArgumentParser(
        description='cPanel Exporter for Prometheus. Scrapes the Statistics panel, MySQL, PostGreSQL and email '
                    'accounts information using cPanel built-in UAPI.')
    parser.add_argument('-P', '--port', type=int, default=9123, help='Port to serve the exporter on. Default is 9123.')
    return parser.parse_args()


if __name__ == '__main__':
    args = parse_arguments()
    app.run(host='0.0.0.0', port=args.port)

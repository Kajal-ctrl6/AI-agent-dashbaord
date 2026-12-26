# BI Agent: AI Dashboard Builder

Upload an Excel or CSV file, describe the dashboard you want in plain English, check a live preview, and get a **real Power BI project** that opens in Power BI Desktop and can be edited like any other report.

![Preview screen](docs/preview.png)

## What it does

| Step | What happens |
|---|---|
| 1. Upload | Reads .xlsx, .xls and .csv, one or several sheets. Detects types, blanks, duplicates and quality problems. You can rename columns and correct types. The original file is never changed. |
| 2. Describe | Press **Generate Dashboard Automatically**, or write your own description. |
| 3. Check the plan | Edit KPIs, DAX, charts, slicers, filters, layout and colours before anything is generated. |
| 4. Preview and refine | Try the slicers. Change things by typing, such as "show only the top 5 products". |
| 5. Export | Writes a Power BI project (.pbip) with data model, DAX measures, calendar table, visuals, slicers, filters and theme. |

It also exports the prepared data (Excel), the DAX measures, the specification (JSON), a data quality report and an analysis summary.

## Start it on Windows

You need Python 3.12 or newer and, to open the result, Power BI Desktop (free, from the Microsoft Store).

1. Extract the ZIP file. Right-click it and choose **Extract All**.
2. Open the folder and double-click **Start BI Agent.bat**.
3. The first start installs what the app needs. This takes a few minutes and needs internet.
4. The app opens in your browser. Keep the black window open while you use it.

If Windows shows a blue "Windows protected your PC" box, choose **More info > Run anyway**.

<details><summary>Start it by hand (Windows, macOS, Linux)</summary>

```
python -m venv .venv
.venv\Scripts\activate          (macOS and Linux: source .venv/bin/activate)
pip install -r requirements.txt
streamlit run app.py
```
</details>

## First dashboard in two minutes

1. Open **New Dashboard** and press **Sales orders** to load the example file, then **Continue**.
2. Press **Sales example** to fill in this description, then **Create the plan**:

   > Build me a professional sales dashboard with total revenue, profit margin, monthly sales trend, regional performance, top 10 products, and slicers for year, region and category. Use a black and emerald green theme.

3. Press **Preview dashboard**, try the slicers, then **Export to Power BI** and **Generate Power BI project**.
4. Press **Open in Power BI Desktop**.
5. In Power BI, click **Refresh now** in the yellow bar. The visuals fill in.
6. To keep one single file, use **File > Save as** and choose Power BI file (*.pbix).

## Writing good descriptions

Lists work best, above all without an OpenAI key:

```
Create a sales performance dashboard with a dark green theme.

KPIs:
- Total Sales
- Profit Margin
- Sales growth year over year

Charts:
- Monthly sales trend as a line chart
- Sales by category as a donut chart
- Top 10 products by profit

Slicers: Year, Region
Only show North and South.
```

If something cannot be done with your data, the app says why and names columns you could use. If a word fits two columns, it asks. It never swaps in another column without telling you.

Changes you can type in step 4: *change the donut chart to a bar chart, move slicers to the left, add a year over year growth KPI, change the theme to dark blue, show only the top 5 products, add a monthly profit trend, remove the pie chart, make the KPI cards compact, add a customer segmentation chart, only show 2024, rename Total Sales to Revenue.*

## Optional: OpenAI

The app works fully without a key. With one it understands longer, free-form texts better.

1. Copy **.env.example** and name the copy **.env**.
2. Open it in Notepad and put your key after `OPENAI_API_KEY=`.
3. Close the black window and start the app again. **Settings** has a button to test the connection.

Only column names, types and statistics are sent. Rows are never sent, and columns that look personal (names, e-mail, phone) go without example values. OpenAI answers must fit a fixed structure and pass the same checks as your own edits. AI output is never run as code.

## Optional: publish to the Power BI service

You do not need this, or a Power BI Pro licence, to use reports on your PC. The easiest way to publish is **Home > Publish** in Power BI Desktop.

To publish from the app, put a Fabric access token in `POWERBI_ACCESS_TOKEN` (for example from `az account get-access-token --resource https://api.fabric.microsoft.com`). The app lists only workspaces in which your account may create content and asks for confirmation. After publishing, open the semantic model in the workspace and refresh it once.

## How it works

```
file -> data profile -> draft (AI or rules) -> validation -> DashboardSpec -> preview (Plotly)
                                                                 |
                                   edits and chat change it -----+-----> Power BI project (PBIP)
```

| Folder | Content |
|---|---|
| `agents/` | Profiling, analysis, prompt reading, KPIs and DAX, chart choice, design, refinement, validation |
| `dashboard/` | The specification, the layout and the preview |
| `powerbi/` | Data model (TMDL), report (PBIR), theme, DAX, checks, optional publishing |
| `ui/` and `app.py` | The screens |
| `utils/` | Reading files, preparing data, OpenAI, history, reports |
| `data/` | Example files, your projects and exports |
| `tests/` | Run with `pip install -r requirements-dev.txt` and `pytest` |

The agents pass each other Pydantic models, never free text. The preview calculates each KPI in Python with the same definition the DAX uses, and both use the same layout. Generated files are checked against Microsoft's published schemas, and every field used by a visual must exist in the model.

Your uploads are copied to `data/projects`, so that old projects can be reopened. **Dashboard History** can delete them. Nothing leaves your computer unless you add a key or token.

## Tools and technologies

| Area | Used | What for |
|---|---|---|
| Language | Python 3.13 (3.12 also works) | The whole app |
| User interface | Streamlit, custom CSS | The five-step wizard, projects, history and settings |
| Data | pandas, NumPy | Reading, profiling and preparing data, calculating the preview |
| Excel files | openpyxl, xlrd | Reading .xlsx and .xls, writing the Excel exports |
| Charts | Plotly | The interactive dashboard preview |
| Understanding text | Built-in rules, RapidFuzz | Reading descriptions and matching words to column names, without internet |
| AI (optional) | OpenAI API with structured outputs | Understanding longer, free-form descriptions; needs your own key |
| Validation | Pydantic, jsonschema, referencing | Checking every plan and every generated report file |
| Power BI | Power BI Desktop, PBIP, PBIR, TMDL | The project, report and data model formats the app writes |
| Power BI languages | DAX, Power Query M | Measures, data loading and the calendar table |
| Publishing (optional) | Microsoft Fabric REST API, Requests | Sending a report to a Power BI workspace |
| Settings | python-dotenv | Reading keys and options from `.env` |
| Testing | pytest, Streamlit AppTest | Automated tests of the logic, the exports and the screens |

The exact package versions are in `requirements.txt` and `requirements-dev.txt`.

## Known limitations

- Power BI Desktop is the final judge. The app checks the files, but only Power BI can confirm that a report works.
- One report page per project. One table plus a calendar table; several sheets are combined into one table.
- No maps, treemaps, waterfalls, histograms or weekly steps yet. The app offers the closest chart and says so.
- KPIs with hand-written DAX show "–" in the preview. Power BI calculates them.
- The DAX check knows common functions. It may refuse unusual but valid DAX; add that in Power BI Desktop.
- Data up to about 4 MB compressed is stored inside the report, so refreshing does not pick up changes in your Excel file. Choose **Linked CSV file** in step 5 to read from disk, or export again.
- Reports with more than about 20 visuals can be slow on PCs with little memory. Close other programs first.
- Power BI and the preview draw fonts and spacing slightly differently.
- The OpenAI connection and publishing were tested with simulated answers, not with a real account.

## If something goes wrong

| Problem | What to do |
|---|---|
| "Python was not found" | Install Python from python.org and tick **Add python.exe to PATH**. |
| Power BI says a path is too long | Export to a short folder such as `C:\PBI` (step 5, **Save in folder**). |
| Visuals are empty | Click **Refresh now**, or **Home > Refresh**. |
| Power BI cannot open the project | Update Power BI Desktop. The project format needs a recent version. |
| Numbers were read as text or dates look wrong | Step 1, **Columns and types** and **Reading options**. |

The bundled schemas and base theme in `powerbi/` come from Microsoft's public repositories (MIT licence).
